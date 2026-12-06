import socket
import json
import struct
import argparse
import sys
import threading
import queue
import hashlib
import os
from pathlib import Path

MAX_MESSAGE = 65536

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
        description="Tic-Tac-Toe TCP client"
    )

    parser.add_argument(
        "-i",
        "--ip",
        required=True,
        help="Server DNS hostname"
    )

    parser.add_argument(
        "-p",
        "--port",
        type=validate_port,
        required=True,
        help="Server port number (1024-65535)"
    )

    return parser.parse_args()


def recv_exact(sock, length):
    data = b""

    while len(data) < length:
        chunk = sock.recv(length - len(data))

        if not chunk:
            return None

        data += chunk

    return data


def send_message(sock, message):
    payload = json.dumps(message).encode("utf-8")
    header = struct.pack("!I", len(payload))

    sock.sendall(header + payload)


def receive_message(sock):
    header = recv_exact(sock, 4)

    if header is None:
        return None

    length = struct.unpack("!I", header)[0]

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


def display_board(board):
    print()

    for row_index, row in enumerate(board):
        display_row = [
            cell if cell else " "
            for cell in row
        ]

        print(
            f" {display_row[0]} | "
            f"{display_row[1]} | "
            f"{display_row[2]} "
        )

        if row_index < 2:
            print("---+---+---")

    print()


def get_player_name():
    while True:
        player_name = input(
            "Enter player name: "
        ).strip()

        if player_name:
            return player_name

        print(
            "Player name cannot be empty."
        )


def get_move():
    while True:
        try:
            row = int(
                input(
                    "Enter row (0-2): "
                )
            )

            col = int(
                input(
                    "Enter column (0-2): "
                )
            )

            if (
                row not in range(3)
                or col not in range(3)
            ):
                print(
                    "Row and column must be "
                    "between 0 and 2."
                )

                continue

            return row, col

        except ValueError:
            print(
                "Please enter numbers only."
            )


def make_move_message(
    request_number,
    game_id,
    player_id,
    state_version,
    row,
    col
):
    return {
        "version": 1,
        "msg_type": "MOVE",
        "request_id":
            f"REQ-{request_number:03d}",
        "game_id": game_id,
        "player_id": player_id,
        "state_version": state_version,
        "payload": {
            "row": row,
            "col": col
        }
    }


def credential_path(args, name):
    # Keep the private token outside the Git repository.
    key = f"{args.ip.lower()}:{args.port}:{name}".encode("utf-8")
    return Path.home() / ".cs457_sessions" / hashlib.sha256(key).hexdigest()


def read_token(path):
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def save_token(path, token):
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(token)
        os.replace(temporary, path)
    except OSError as error:
        print(f"Could not save reconnection credentials: {error}")


class GameInput:
    """Read moves separately so server notifications can arrive at any time."""
    def __init__(self, sock, events):
        self.sock = sock
        self.events = events
        self.condition = threading.Condition()
        self.allowed = False
        self.finished = False
        self.player_id = None
        self.game_id = None
        self.version = 0
        self.request_number = 2

    def update(self, response, allowed):
        with self.condition:
            self.player_id = response.get("player_id") or self.player_id
            self.game_id = response.get("game_id") or self.game_id
            self.version = response.get("state_version", self.version)
            self.allowed = allowed
            self.condition.notify_all()

    def stop(self):
        with self.condition:
            self.finished = True
            self.allowed = False
            self.condition.notify_all()

    def run(self):
        try:
            while True:
                with self.condition:
                    self.condition.wait_for(lambda: self.allowed or self.finished)
                    if self.finished:
                        return
                    version = self.version
                print("Your turn.", flush=True)
                row, col = get_move()
                with self.condition:
                    if self.finished:
                        return
                    if not self.allowed or version != self.version:
                        print("Move not sent because the game state changed.", flush=True)
                        continue
                    message = make_move_message(self.request_number, self.game_id,
                                                self.player_id, self.version, row, col)
                    self.request_number += 1
                    self.allowed = False
                send_message(self.sock, message)
                print(f"Move sent: row={row}, col={col}", flush=True)
        except (EOFError, OSError) as error:
            self.events.put(("closed", str(error)))


def read_messages(sock, events):
    try:
        while True:
            response = receive_message(sock)
            if response is None:
                events.put(("closed", "Server disconnected."))
                return
            if not isinstance(response, dict):
                raise ValueError("Invalid server message")
            events.put(("message", response))
    except (OSError, ValueError) as error:
        events.put(("closed", f"Connection error: {error}"))


def main():
    args = parse_args()
    try:
        server_ip = socket.gethostbyname(args.ip)
    except socket.gaierror:
        print(f"[ERROR] Unable to resolve DNS hostname '{args.ip}'.")
        print("Please check your Cisco router DNS configuration ('ip dns server' / 'ip host') or verify the hostname spelling.")
        return 1

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    game_input = None
    try:
        sock.connect((server_ip, args.port))
        print(f"Connected to {args.ip}:{args.port} (resolved IP: {server_ip})", flush=True)
        name = get_player_name()
        path = credential_path(args, name)
        payload = {"player_name": name}
        token = read_token(path)
        if token:
            payload["resume_token"] = token
        send_message(sock, {"version": 1, "msg_type": "CONNECT", "request_id": "REQ-001",
                            "game_id": None, "player_id": None, "state_version": 0,
                            "payload": payload})
        events = queue.Queue()
        game_input = GameInput(sock, events)
        threading.Thread(target=read_messages, args=(sock, events), daemon=True).start()
        threading.Thread(target=game_input.run, daemon=True).start()
        while True:
            try:
                event, response = events.get(timeout=0.2)
            except queue.Empty:
                continue
            if event == "closed":
                print(response or "Connection closed.")
                print("To reconnect, run the client again with the same hostname, port and player name.")
                return 1
            kind = response.get("msg_type")
            data = response.get("payload", {})
            pid = response.get("player_id") or game_input.player_id
            if kind == "LOBBY_WAIT":
                if data.get("resume_token"):
                    save_token(path, data["resume_token"])
                game_input.update(response, False)
                print(data.get("message", "Waiting for Player 2"))
                continue
            if kind == "ERROR":
                print(f"Server error: {data.get('message', 'Unknown error')}")
                if not pid:
                    return 1
                if "board" not in data:
                    continue
                if data.get("message") == "Board position is already occupied":
                    print("Try another position.")
            elif kind == "GAME_START":
                print("\nGame started!")
                for player in data.get("players", []):
                    print(f"{player['player_id']}: {player['player_name']} ({player['symbol']})")
                print(f"You are {pid}")
            elif kind == "STATE_RESUME":
                print("\nSTATE_RESUME: Game state restored.")
                print(data.get("message", "Player reconnected."))
                print(f"You are {pid}")
            elif kind == "STATE_UPDATE":
                print("\nGame state updated.")
                if data.get("message"):
                    print(data["message"])
            elif kind == "GAME_OVER":
                game_input.update(response, False)
                if data.get("board"):
                    display_board(data["board"])
                print(f"Game over: {data.get('result', 'UNKNOWN')}")
                winner = data.get("winner_player_id")
                if winner:
                    print(f"Winner: {winner}")
                    print("You won!" if winner == pid else "The other player won.")
                print(f"Scores: {data.get('scores')}")
                return 0
            else:
                print(f"Received message: {kind}")
                continue
            if data.get("board"):
                display_board(data["board"])
            turn = data.get("current_turn", data.get("first_turn"))
            print(f"Scores: {data.get('scores')}")
            print(f"Current turn: {turn}")
            if data.get("paused"):
                print("Game paused. Waiting for reconnect...")
                game_input.update(response, False)
            else:
                game_input.update(response, turn == pid)
                if turn != pid:
                    print("Waiting for the other player's move...")
    except KeyboardInterrupt:
        print("\nClient disconnected. Re-run with the same name to resume within the grace period.")
        return 0
    except (OSError, EOFError, ValueError) as error:
        print(f"Connection error: {error}")
        return 1
    finally:
        if game_input:
            game_input.stop()
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sock.close()


if __name__ == "__main__":
    sys.exit(main())
