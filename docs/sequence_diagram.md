# Tic-Tac-Toe State and Score Broadcast Sequence

## Sequence Diagram

This diagram shows how a player move is handled by the server and how the updated game state is sent to both players.

```mermaid
sequenceDiagram
    participant P1 as Player 1
    participant S as Server
    participant P2 as Player 2
        P1->>S: MOVE request
    Note over S: Check turn, row, col, and board position
        alt Move is valid
        Note over S: Update board, switch turn, increase state_version
        S->>P1: STATE_UPDATE
        S->>P2: STATE_UPDATE
                alt Game continues
            Note over S: Wait for the next MOVE
        else Game ends
            Note over S: Determine win or draw and update score
            S->>P1: GAME_OVER
            S->>P2: GAME_OVER
        end
    else Move is invalid or out of turn
        S-->>P1: ERROR - Invalid Move or Not Your Turn
    end
```
## Sprint 5 - Disconnection and Reconnection Sequence

This diagram shows what happens when a player disconnects
during an active game and reconnects within the 60-second
grace period.

```mermaid
sequenceDiagram
    participant P1 as John (P1)
    participant S as Server
    participant P2 as Mark (P2)

    P1->>S: MOVE
    S->>P1: STATE_UPDATE
    S->>P2: STATE_UPDATE

    Note over P1,S: Player 1 disconnects
    Note over S: Preserve board, scores, turn and state_version
    Note over S: Start 60-second grace period

    S->>P2: STATE_UPDATE - Game paused

    alt Valid reconnection within 60 seconds
        P1->>S: CONNECT with player name and resume_token
        Note over S: Validate token and attach replacement socket
        S->>P1: STATE_RESUME
        S->>P2: STATE_RESUME
        Note over P1,P2: Both players have the restored game state

        P2->>S: MOVE
        S->>P1: STATE_UPDATE
        S->>P2: STATE_UPDATE

        P1->>S: Winning MOVE
        S->>P1: GAME_OVER
        S->>P2: GAME_OVER

    else Grace period expires
        S->>P2: GAME_OVER - ABANDONED
        Note over S: End the game without awarding a win
    end
```

## Sprint 5 Test Result

During the CML test, John disconnected after state_version 3.
The server preserved the board, scores, and current turn.

Mark received a notification that John had disconnected.
John restarted the client and successfully reconnected.

Both players received STATE_RESUME and continued the game.
The server processed the remaining moves through
state_version 5.

John won the game, and both clients displayed the same
final board and score.