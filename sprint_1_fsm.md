# Tic-Tac-Toe Game State Machine

## Server-Side State Design

I decided to keep the state machine based on what the
server is actually doing instead of making a separate
state for every message.

The server uses these conceptual states:

- `INIT` - The server is ready but no game has started.
- `WAITING_FOR_PLAYERS` - The server waits for two players.
- `GAME_START` - Assigns P1/P2, X/O, and creates the board.
- `PLAYER_TURN` - Waits for the current player's move.
- `EVALUATE_MOVE` - Checks whether the move is allowed.
- `TEMPORARILY_DISCONNECTED` - Pauses the game and
  preserves the current game state.
- `GAME_OVER` - The match ends by win, draw, or abandonment.
- `CLEANUP` - Clears game data after connections close.

I separated PLAYER_TURN and EVALUATE_MOVE because
receiving a move and checking whether it is valid are
two different jobs. An invalid move returns an ERROR
without changing the board or the player's turn.

## Sprint 5 Reconnection Update

In the original design, a disconnected player would
immediately lose the game by forfeit. I updated this
behavior in Sprint 5.

The server now keeps the board, scores, current turn,
player information, and state version for 60 seconds
after a player disconnects during an active game.

The returning player runs the client again using the
same hostname, port, and player name. The client uses
its saved resume token to reconnect to the session.

The server sends STATE_RESUME with the preserved game
state. Gameplay continues when both players are connected.

If the grace period expires, the game ends with an
ABANDONED result instead of awarding a forfeit win.

## State Diagram

```mermaid
stateDiagram-v2
    [*] --> INIT

    INIT --> WAITING_FOR_PLAYERS: Server starts

    WAITING_FOR_PLAYERS --> WAITING_FOR_PLAYERS: First player joins
    WAITING_FOR_PLAYERS --> WAITING_FOR_PLAYERS: Player leaves before game starts
    WAITING_FOR_PLAYERS --> GAME_START: Second player joins

    GAME_START --> PLAYER_TURN: Send GAME_START

    PLAYER_TURN --> EVALUATE_MOVE: Receive MOVE
    PLAYER_TURN --> PLAYER_TURN: Invalid message / ERROR
    PLAYER_TURN --> TEMPORARILY_DISCONNECTED: Player disconnects

    EVALUATE_MOVE --> PLAYER_TURN: Invalid move / ERROR
    EVALUATE_MOVE --> PLAYER_TURN: Valid move / STATE_UPDATE
    EVALUATE_MOVE --> GAME_OVER: Win or draw

    TEMPORARILY_DISCONNECTED --> TEMPORARILY_DISCONNECTED: Still waiting for players
    TEMPORARILY_DISCONNECTED --> PLAYER_TURN: Both connected / STATE_RESUME
    TEMPORARILY_DISCONNECTED --> GAME_OVER: Grace period expires / ABANDONED

    GAME_OVER --> CLEANUP: All client connections closed
    CLEANUP --> INIT: Reset game data
```

## State Preservation

The server preserves the following information:

- Game board
- Player IDs and names
- Player symbols
- Current turn
- Scores
- State version
- Reconnection credentials

The server is responsible for maintaining the official
game state. Both clients receive updated state information
from the server.

## Sprint 5 Testing Result

During CML testing, John (P1) disconnected after
state_version 3. Mark (P2) received a waiting message.

John reconnected within the grace period, and both
clients received the restored game state.

The game continued through state_version 4 and
state_version 5 without losing the previous moves.

John won the game, and both clients displayed the
same final board and score.