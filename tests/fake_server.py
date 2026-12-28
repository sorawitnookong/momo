"""A stand-in for Minecraft: same console lines, stdin commands and RCON."""

import os
import socketserver
import struct
import sys
import threading
import time

args = dict(a.split("=", 1) for a in sys.argv[1:])


def say(text):
    print(f"[12:00:00] [Server thread/INFO]: {text}", flush=True)


def handle(cmd):
    if cmd == "stop":
        say("Stopping server")
        os._exit(0)
    if cmd == "die":
        os._exit(1)
    if cmd != "hang":
        say(f"ran {cmd}")


class Rcon(socketserver.StreamRequestHandler):
    def handle(self):
        while head := self.rfile.read(4):
            data = self.rfile.read(struct.unpack("<i", head)[0])
            rid, kind = struct.unpack("<ii", data[:8])
            body = data[8:-2].decode()
            if kind == 3 and body != args["password"]:
                rid = -1
            text = b"Saved the game" if body == "save-all flush" and "mute" not in args else b""
            reply = struct.pack("<ii", rid, 2) + text + b"\0\0"
            self.wfile.write(struct.pack("<i", len(reply)) + reply)
            self.wfile.flush()
            if kind == 2:
                handle(body)


say("Starting minecraft server")
time.sleep(float(args.get("delay", 0)))
rcon = socketserver.ThreadingTCPServer(("127.0.0.1", int(args["rcon"])), Rcon)
threading.Thread(target=rcon.serve_forever, daemon=True).start()
say('Done (0.1s)! For help, type "help"')
for line in sys.stdin:
    handle(line.strip())
time.sleep(60)  # input closed: keep running, as Minecraft does
