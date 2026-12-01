"""
MQTT Tic-Tac-Toe (room-code version)

Setup:
    pip install ttkbootstrap "paho-mqtt>=2.0"

How pairing works:
    1. Both players type the same class code and room code, then click Connect.
    2. Each client publishes a RETAINED "I'm here" message with a random number.
    3. Each client subscribes to all the "I'm here" messages in the room.
    4. Once two players are seen, the one with the LOWER random number is X.
    5. A Last Will message clears your "I'm here" message if you disconnect.

Topics (base = ttt/<class code>/<room code>):
    base/players/<my id>   retained   who is in the room (and their random number)
    base/move              QoS 1      {"mark": "X", "cell": 4}
    base/reset             QoS 1      start a new game
"""

import json
import queue
import random
import time
import uuid

import paho.mqtt.client as mqtt
import ttkbootstrap as ttk
from ttkbootstrap.constants import *

BROKER = "broker.hivemq.com"   # public broker: anyone can see these messages!
PORT = 1883

WIN_LINES = [
    (0, 1, 2), (3, 4, 5), (6, 7, 8),   # rows
    (0, 3, 6), (1, 4, 7), (2, 5, 8),   # columns
    (0, 4, 8), (2, 4, 6),              # diagonals
]


class TicTacToeApp:
    def __init__(self, root):
        self.root = root
        root.title("MQTT Tic-Tac-Toe")

        # Every client needs a unique id. Two clients with the same id
        # will keep kicking each other off the broker.
        self.my_id = uuid.uuid4().hex[:8]
        self.my_roll = random.randint(0, 1_000_000)   # used to decide who is X
        self.my_ts = time.time()

        self.client = None
        self.base = ""
        self.msgs = queue.Queue()   # MQTT thread -> GUI thread

        self.players = {}           # id -> {"roll": ..., "ts": ...}
        self.pair = ()              # the two player ids currently playing
        self.mark = None            # "X", "O", or None (not paired yet)
        self.board = [""] * 9
        self.turn = "X"
        self.winner = None          # "X", "O", "draw", or None

        self.build_connect_screen()
        self.build_game_screen()
        self.connect_frame.pack(padx=30, pady=30)

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.poll_queue()

    # ------------------------------------------------------------------
    # GUI
    # ------------------------------------------------------------------
    def build_connect_screen(self):
        f = ttk.Frame(self.root)
        self.connect_frame = f

        ttk.Label(f, text="Tic-Tac-Toe over MQTT", font=("Helvetica", 18, "bold")).grid(
            row=0, column=0, columnspan=2, pady=(0, 15))

        ttk.Label(f, text="Class code:").grid(row=1, column=0, sticky=E, pady=5, padx=5)
        self.class_var = ttk.StringVar()
        ttk.Entry(f, textvariable=self.class_var, width=20).grid(row=1, column=1)

        ttk.Label(f, text="Room code:").grid(row=2, column=0, sticky=E, pady=5, padx=5)
        self.room_var = ttk.StringVar()
        ttk.Entry(f, textvariable=self.room_var, width=20).grid(row=2, column=1)

        self.error_label = ttk.Label(f, text="", bootstyle=DANGER)
        self.error_label.grid(row=3, column=0, columnspan=2, pady=5)

        ttk.Button(f, text="Connect", bootstyle=SUCCESS, command=self.connect).grid(
            row=4, column=0, columnspan=2, pady=10)

    def build_game_screen(self):
        f = ttk.Frame(self.root)
        self.game_frame = f

        self.info_label = ttk.Label(f, text="", font=("Helvetica", 11))
        self.info_label.pack(pady=(15, 0))

        self.status_label = ttk.Label(f, text="", font=("Helvetica", 14, "bold"))
        self.status_label.pack(pady=10)

        # A custom button style so the X and O are big.
        ttk.Style().configure("Cell.TButton", font=("Helvetica", 36, "bold"))

        grid = ttk.Frame(f)
        grid.pack(padx=20)
        self.cells = []
        for i in range(9):
            b = ttk.Button(grid, text="", style="Cell.TButton", width=4,
                           command=lambda i=i: self.on_cell_click(i))
            b.grid(row=i // 3, column=i % 3, padx=3, pady=3, ipady=10)
            self.cells.append(b)

        ttk.Button(f, text="New game", bootstyle=(OUTLINE, SECONDARY),
                   command=self.request_reset).pack(pady=15)

    def refresh_board(self):
        for i, b in enumerate(self.cells):
            b.configure(text=self.board[i])

    def refresh_status(self):
        if self.mark is None:
            if self.my_id not in self.pair and len(self.players) > 2:
                text = "Room is full"
            elif len(self.players) < 2 and self.pair == ():
                text = "Waiting for an opponent..."
            else:
                text = "Waiting for an opponent..."
        elif self.winner == "draw":
            text = "It's a draw!"
        elif self.winner:
            text = "You win!" if self.winner == self.mark else "You lose."
        elif self.turn == self.mark:
            text = "Your turn"
        else:
            text = "Opponent's turn"
        self.status_label.configure(text=text)

        you = f"You are {self.mark}" if self.mark else "Not paired yet"
        self.info_label.configure(text=f"{you}   |   room: {self.base}")

    # ------------------------------------------------------------------
    # MQTT
    # ------------------------------------------------------------------
    def connect(self):
        class_code = self.class_var.get().strip()
        room_code = self.room_var.get().strip()
        if not class_code or not room_code:
            self.error_label.configure(text="Enter both a class code and a room code.")
            return
        # + # and / have special meaning in MQTT topics, so don't allow them.
        if any(ch in class_code + room_code for ch in "+#/"):
            self.error_label.configure(text="Codes can't contain + # or /")
            return

        self.base = f"ttt/{class_code}/{room_code}"
        self.my_topic = f"{self.base}/players/{self.my_id}"

        # paho-mqtt 2.x needs the callback API version as the first argument.
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.my_id)

        # Last Will: if we vanish without saying goodbye, the broker publishes
        # this for us. An EMPTY retained message deletes our "I'm here" message.
        self.client.will_set(self.my_topic, payload=b"", qos=1, retain=True)

        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message

        try:
            self.client.connect(BROKER, PORT, keepalive=30)
        except OSError as e:
            self.error_label.configure(text=f"Couldn't reach broker: {e}")
            return
        self.client.loop_start()   # runs MQTT in a background thread

        self.connect_frame.pack_forget()
        self.game_frame.pack()
        self.refresh_status()

    def on_connect(self, client, userdata, flags, reason_code, properties):
        # Runs in the MQTT thread. MQTT calls like subscribe/publish are safe here.
        client.subscribe([
            (f"{self.base}/players/+", 1),   # + matches any single player id
            (f"{self.base}/move", 1),
            (f"{self.base}/reset", 1),
        ])
        # Announce ourselves. retain=True means players who join LATER still see us.
        hello = json.dumps({"roll": self.my_roll, "ts": self.my_ts})
        client.publish(self.my_topic, hello, qos=1, retain=True)

    def on_message(self, client, userdata, msg):
        # Don't touch the GUI from here! This is not the GUI thread.
        # Drop the message in a queue and let the GUI thread pick it up.
        self.msgs.put((msg.topic, msg.payload))

    def poll_queue(self):
        """Runs in the GUI thread every 50 ms and handles waiting messages."""
        try:
            while True:
                topic, payload = self.msgs.get_nowait()
                self.handle_message(topic, payload)
        except queue.Empty:
            pass
        self.root.after(50, self.poll_queue)

    # ------------------------------------------------------------------
    # Handling messages
    # ------------------------------------------------------------------
    def handle_message(self, topic, payload):
        if "/players/" in topic:
            player_id = topic.rsplit("/", 1)[1]
            if payload:
                self.players[player_id] = json.loads(payload)
            else:
                self.players.pop(player_id, None)   # empty message = they left
            self.update_roles()

        elif topic.endswith("/move"):
            data = json.loads(payload)
            self.apply_move(data["mark"], data["cell"])

        elif topic.endswith("/reset"):
            self.reset_board()

    def update_roles(self):
        """Work out who is X and who is O from the 'I'm here' messages."""
        # The first two players to arrive get to play; anyone else sees "Room is full".
        by_arrival = sorted(self.players, key=lambda p: (self.players[p]["ts"], p))
        first_two = by_arrival[:2]

        if self.my_id not in first_two or len(first_two) < 2:
            self.mark = None
            new_pair = ()
        else:
            # Lower random number becomes X.
            x_id, o_id = sorted(first_two, key=lambda p: (self.players[p]["roll"], p))
            self.mark = "X" if self.my_id == x_id else "O"
            new_pair = (x_id, o_id)

        # If the pairing changed (someone joined or left), start fresh.
        if new_pair != self.pair:
            self.pair = new_pair
            self.reset_board()
        self.refresh_status()

    def apply_move(self, mark, cell):
        # Both players run this for every move, including their own,
        # so both boards always agree with what the broker delivered.
        if self.winner or self.board[cell] or mark != self.turn:
            return
        self.board[cell] = mark
        self.turn = "O" if mark == "X" else "X"
        self.check_winner()
        self.refresh_board()
        self.refresh_status()

    def check_winner(self):
        for a, b, c in WIN_LINES:
            if self.board[a] and self.board[a] == self.board[b] == self.board[c]:
                self.winner = self.board[a]
                return
        if all(self.board):
            self.winner = "draw"

    def reset_board(self):
        self.board = [""] * 9
        self.turn = "X"
        self.winner = None
        self.refresh_board()
        self.refresh_status()

    # ------------------------------------------------------------------
    # Player actions
    # ------------------------------------------------------------------
    def on_cell_click(self, cell):
        if self.mark is None or self.winner:
            return
        if self.turn != self.mark or self.board[cell]:
            return
        # We don't change our own board here. We publish the move and wait
        # for it to come back from the broker like everyone else's.
        move = json.dumps({"mark": self.mark, "cell": cell})
        self.client.publish(f"{self.base}/move", move, qos=1)

    def request_reset(self):
        if self.client and self.mark:
            self.client.publish(f"{self.base}/reset", "new", qos=1)

    def on_close(self):
        if self.client:
            # A clean exit does NOT trigger the Last Will, so clear our own message.
            info = self.client.publish(self.my_topic, b"", qos=1, retain=True)
            info.wait_for_publish(timeout=2)
            self.client.loop_stop()
            self.client.disconnect()
        self.root.destroy()


if __name__ == "__main__":
    app_window = ttk.Window(themename="flatly")
    TicTacToeApp(app_window)
    app_window.mainloop()