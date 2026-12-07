# CS 457 Final Project - TCP Tic-Tac-Toe

## Project Description

This is a two-player Tic-Tac-Toe game built using Python
and TCP sockets. The server manages the game board,
player turns, scores, and game state. Two clients connect
to the server and play through the terminal.

## Requirements

- Python 3
- Cisco Modeling Labs (CML)
- Wireshark
- Git

The application uses Python standard libraries.

## Running the Game Locally

Start the server in a terminal:

```bash
python server.py -p 8080
```

Open two separate terminals and run the client in each:

```bash
python client.py -i localhost -p 8080
```

Enter a different player name for each client.
For testing, I used John and Mark.

## Command-Line Arguments

| Argument | Description |
|---|---|
| -i | Server IP address or hostname |
| -p | TCP port number |

The -i argument is used by the client.

## CML Network Setup

The network consists of two Alpine Linux clients,
one Alpine Linux server, one Cisco IOSv router,
and one external NAT connector.

| Device | IP Address |
|---|---|
| JG-Client1 | 192.168.10.2 |
| JG-Client2 | 192.168.11.2 |
| JG-Server | 192.168.20.100 |
| JG-R1 G0/1 | 192.168.10.1 |
| JG-R1 G0/2 | 192.168.11.1 |
| JG-R1 G0/3 | 192.168.20.1 |

Import sprint_5_topology.yaml into CML.
Verify the router configuration, DHCP, DNS, and NAT.
Configure the server with its static IP address,
default gateway, and DNS server.

Install Python on all three Alpine nodes:

```bash
sudo apk add --no-cache python3
```

Copy server.py to JG-Server and client.py to both
client nodes.

Start the server:

```bash
python3 server.py -p 8080
```

Start each client:

```bash
python3 client.py -i server.gomes.edu -p 8080
```

## Sprint 5 - Network Testing

Network conditions applied to the Client 1 link:

- Latency: 200 ms
- Jitter: 20 ms
- Packet loss: 10%

The game was tested under normal and degraded network
conditions. Both clients were able to complete a game
and maintain the same board and final score.

## Stateful Reconnection

When a player disconnects during a game, the server
preserves the board, scores, and current turn for a
60-second grace period.

The disconnected player can restart the client using
the same hostname, port, and player name to resume
the game.

## Wireshark Results

TCP retransmissions, connection timeouts, and RTT
delays were observed during testing. Duplicate ACKs
and out-of-order packets were not observed in the
collected captures.

## Repository Layout

- client.py - Game client
- server.py - Game server
- docs/ - Project documentation
- screenshots/ - Testing evidence
- sprint_4_topology.yaml - Sprint 4 topology
- sprint_5_topology.yaml - Updated CML topology
- sprint_5_degraded_network.pcap - Primary packet capture
- sprint_5_additional_tcp_capture.pcap - Additional TCP capture

## Sprint 5 - Final Video Walkthrough

The final video includes two parts:

- Part 1: Network and Protocol Architecture
- Part 2: Live Gameplay and Stateful Reconnection

The video demonstrates the CML network setup, DHCP, DNS,
TCP protocol, Wireshark analysis, network impairment,
live gameplay, and player reconnection without losing
the game state.

[Download the Final Project Video](./sprint_5_video_walkthrough.mp4)
