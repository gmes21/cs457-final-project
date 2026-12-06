import socket
import threading
import json
import struct
import argparse
import queue
import secrets
import time

HOST = "0.0.0.0"
GAME_ID = "GAME-001"
GRACE_SECONDS = 60
MAX_MESSAGE = 65536

# One lock protects the room, player records, board and message ordering.
game_lock = threading.Lock()
clients = {}
board = [["", "", ""] for _ in range(3)]
current_turn = "P1"
state_version = 0
game_started = False
game_over = False
scores = {"P1": 0, "P2": 0, "draws": 0}

def validate_port(value):
    try:
        port = int(value)

    except ValueError:
        raise argparse.ArgumentTypeError(
            "Port must be an integer."
        )

    if port < 1024 or port > 65535:
        raise argparse.ArgumentTypeError(
            "Port must be between 1024 and 65535."
        )

    return port


def parse_args():
    parser = argparse.ArgumentParser(
        description="Tic-Tac-Toe TCP server"
    )

    parser.add_argument(
        "-p",
        "--port",
        type=validate_port,
        required=True,
        help="Port number for the server (1024-65535)"
    )

    return parser.parse_args()


def recv_exact(sock, length):
    data = b""

    while len(data) < length:
        chunk = sock.recv(
            length - len(data)
        )

        if not chunk:
            return None

        data += chunk

    return data


def receive_message(sock):
    header = recv_exact(
        sock,
        4
    )

    if header is None:
        return None

    length = struct.unpack(
        "!I",
        header
    )[0]

    if not 0 < length <= MAX_MESSAGE:
        raise ValueError("Invalid message length")

    payload = recv_exact(
        sock,
        length
    )

    if payload is None:
        return None

    return json.loads(
        payload.decode("utf-8")
    )


def send_message(sock, message):
    payload = json.dumps(
        message
    ).encode("utf-8")

    header = struct.pack(
        "!I",
        len(payload)
    )

    sock.sendall(
        header + payload
    )


def check_winner():
    lines = []

    for row in board:
        lines.append(row)

    for column in range(3):
        lines.append(
            [
                board[0][column],
                board[1][column],
                board[2][column]
            ]
        )

    lines.append(
        [
            board[0][0],
            board[1][1],
            board[2][2]
        ]
    )

    lines.append(
        [
            board[0][2],
            board[1][1],
            board[2][0]
        ]
    )

    for line in lines:
        if (
            line[0]
            and line[0] == line[1]
            and line[1] == line[2]
        ):
            return line[0]

    return None


def board_is_full():
    return all(
        cell != ""
        for row in board
        for cell in row
    )


class Connection:
    """Each socket has a reader and a single ordered writer."""
    def __init__(self, sock, address):
        self.sock = sock
        self.address = address
        self.player_id = None
        self.outbox = queue.Queue()

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
        self.outbox.put(None)

    def write_messages(self):
        try:
            while True:
                message = self.outbox.get()
                if message is None:
                    return
                send_message(self.sock, message)
        except OSError as error:
            disconnect(self, type(error).__name__)
            self.close()


def log(message):
    print(message, flush=True)


def packet(kind, player_id=None, payload=None, request_id=None):
    return {
        "version": 1,
        "msg_type": kind,
        "request_id": request_id,
        "game_id": GAME_ID,
        "player_id": player_id,
        "state_version": state_version,
        "payload": payload if payload is not None else {}
    }


def paused():
    return any(p["status"] == "TEMPORARILY_DISCONNECTED"
               for p in clients.values())


def snapshot():
    return {
        "board": [row[:] for row in board],
        "scores": scores.copy(),
        "current_turn": current_turn,
        "paused": paused(),
        "players": [{"player_id": pid, "player_name": p["name"],
                     "symbol": "X" if pid == "P1" else "O",
                     "status": p["status"]}
                    for pid, p in clients.items()]
    }


def broadcast(kind, extra=None):
    # Called with game_lock held. Queueing, not socket I/O, happens here.
    for pid, player in clients.items():
        conn = player["connection"]
        if conn is not None:
            data = snapshot()
            if extra:
                data.update(extra)
            conn.outbox.put(packet(kind, pid, data))


def reset_game():
    global board, current_turn, state_version, game_started, game_over, scores
    clients.clear()
    board = [["", "", ""] for _ in range(3)]
    current_turn = "P1"
    state_version = 0
    game_started = False
    game_over = False
    scores = {"P1": 0, "P2": 0, "draws": 0}


def expire_session(pid, player, deadline):
    global game_over
    with game_lock:
        if (clients.get(pid) is not player or player["deadline"] != deadline
                or player["connection"] is not None or game_over):
            return
        game_over = True
        log(f"{pid} reconnect grace period expired; match ended.")
        broadcast("GAME_OVER", {"result": "ABANDONED",
                               "winner_player_id": None})
        if all(p["connection"] is None for p in clients.values()):
            reset_game()


def disconnect(conn, reason):
    with game_lock:
        pid = conn.player_id
        player = clients.get(pid)
        # A stale reader or writer must not remove a replacement socket.
        if player is None or player["connection"] is not conn:
            return
        player["connection"] = None
        log(f"Client disconnected: {pid} ({reason})")
        if game_over:
            if all(p["connection"] is None for p in clients.values()):
                reset_game()
            return
        if not game_started:
            del clients[pid]
            return
        player["status"] = "TEMPORARILY_DISCONNECTED"
        deadline = time.monotonic() + GRACE_SECONDS
        player["deadline"] = deadline
        log(f"{pid} TEMPORARILY_DISCONNECTED; {GRACE_SECONDS}-second grace period")
        log(f"State preserved: board={board}, scores={scores}, turn={current_turn}, version={state_version}")
        broadcast("STATE_UPDATE", {"message": f"{player['name']} disconnected. Waiting for reconnect...",
                                   "grace_seconds": GRACE_SECONDS})
        timer = threading.Timer(GRACE_SECONDS, expire_session, args=(pid, player, deadline))
        timer.daemon = True
        timer.start()


def register(conn, message):
    global game_started
    payload = message.get("payload")
    if message.get("msg_type") != "CONNECT" or not isinstance(payload, dict):
        return "First message must be CONNECT"
    name = payload.get("player_name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64:
        return "Player name must contain 1 to 64 characters"
    name = name.strip()
    token = payload.get("resume_token")
    with game_lock:
        for pid, player in clients.items():
            if player["name"] != name:
                continue
            if player["connection"] is not None:
                return "Player name is already connected"
            if game_over or not game_started or time.monotonic() >= player["deadline"]:
                return "Reconnection grace period expired"
            if (not isinstance(token, str) or not token.isascii()
                    or not secrets.compare_digest(token, player["token"])):
                return "Invalid reconnection credentials"
            conn.player_id = pid
            player.update(connection=conn, status="CONNECTED", deadline=None)
            log(f"{pid} ({name}) reconnected; replacement socket attached")
            log(f"STATE_RESUME: board={board}, scores={scores}, turn={current_turn}, version={state_version}")
            broadcast("STATE_RESUME", {"message": f"{name} reconnected."})
            return None
        if game_started or game_over or len(clients) >= 2:
            return "Game already has two players"
        pid = "P1" if "P1" not in clients else "P2"
        conn.player_id = pid
        token = secrets.token_hex(24)
        clients[pid] = {"name": name, "token": token, "connection": conn,
                        "status": "CONNECTED", "deadline": None}
        log(f"{pid} ({name}) joined the game")
        # Credentials are sent privately, never in a broadcast or server log.
        conn.outbox.put(packet("LOBBY_WAIT", pid, {"message": "Waiting for Player 2" if len(clients) == 1 else "Joining game...",
                                                   "resume_token": token}, message.get("request_id")))
        if len(clients) == 2:
            game_started = True
            broadcast("GAME_START", {"first_turn": current_turn})
        return None


def send_error(conn, message, reason):
    data = snapshot()
    data["message"] = reason
    conn.outbox.put(packet("ERROR", conn.player_id, data, message.get("request_id")))


def process_move(conn, message):
    global current_turn, state_version, game_over
    pid = conn.player_id
    with game_lock:
        player = clients.get(pid)
        if player is None or player["connection"] is not conn:
            return
        if not game_started or game_over:
            send_error(conn, message, "Game is not active")
            return
        if paused():
            send_error(conn, message, "Game paused while waiting for reconnect")
            return
        if message.get("player_id") != pid or message.get("game_id") != GAME_ID:
            send_error(conn, message, "Invalid player or game ID")
            return
        if message.get("state_version") != state_version:
            send_error(conn, message, "State has changed; try again")
            return
        if pid != current_turn:
            send_error(conn, message, "It is not your turn")
            return
        payload = message.get("payload")
        if not isinstance(payload, dict):
            send_error(conn, message, "Invalid move payload")
            return
        row, col = payload.get("row"), payload.get("col")
        if type(row) is not int or type(col) is not int or row not in range(3) or col not in range(3):
            send_error(conn, message, "Row and column must be between 0 and 2")
            return
        if board[row][col]:
            send_error(conn, message, "Board position is already occupied")
            return
        board[row][col] = "X" if pid == "P1" else "O"
        state_version += 1
        log(f"MOVE {pid}: row={row}, col={col}; state_version={state_version}")
        winner = check_winner()
        if winner:
            scores[pid] += 1
            game_over = True
            broadcast("GAME_OVER", {"result": "WIN", "winner_player_id": pid})
        elif board_is_full():
            scores["draws"] += 1
            game_over = True
            broadcast("GAME_OVER", {"result": "DRAW", "winner_player_id": None})
        else:
            current_turn = "P2" if pid == "P1" else "P1"
            broadcast("STATE_UPDATE")


def handle_client(client_socket, address):
    conn = Connection(client_socket, address)
    reason = "EOF (socket closed)"
    try:
        client_socket.settimeout(30)
        message = receive_message(client_socket)
        if message is None:
            return
        if not isinstance(message, dict):
            raise ValueError("Message must be an object")
        client_socket.settimeout(None)
        error = register(conn, message)
        if error:
            send_message(client_socket, packet("ERROR", payload={"message": error}, request_id=message.get("request_id")))
            return
        threading.Thread(target=conn.write_messages, daemon=True).start()
        while True:
            message = receive_message(client_socket)
            if message is None:
                break
            if not isinstance(message, dict):
                raise ValueError("Message must be an object")
            kind = message.get("msg_type")
            if kind == "MOVE":
                process_move(conn, message)
            elif kind == "DISCONNECT":
                reason = "DISCONNECT message"
                break
            else:
                with game_lock:
                    send_error(conn, message, "Unsupported message type")
    except (OSError, ValueError) as error:
        reason = type(error).__name__
        log(f"Connection error from {address}: {reason}: {error}")
    finally:
        disconnect(conn, reason)
        conn.close()


def main():
    args = parse_args()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_socket:
        server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_socket.bind((HOST, args.port))
        server_socket.listen()
        log(f"Server listening on {HOST}:{args.port}")
        try:
            while True:
                sock, address = server_socket.accept()
                log(f"Client connected: {address}")
                threading.Thread(target=handle_client, args=(sock, address), daemon=True).start()
        except KeyboardInterrupt:
            log("Server shutting down.")


if __name__ == "__main__":
    main()
