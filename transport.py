import socket

class UDPSocket:
    def __init__(self, bind_port=0):
        # bind_port=0 means "let the OS pick a free port for me"
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Allow sending to 255.255.255.255 (LAN broadcast)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.sock.bind(("0.0.0.0", bind_port))
        self.sock.setblocking(False)
        self.bind_port = self.sock.getsockname()[1]

    def send(self, addr, data):
        # UDP doesn't guarantee delivery anyway; if the OS rejects it, drop.
        try:
            self.sock.sendto(data, addr)
        except OSError:
            print(f"Could not send data:{data} to {addr}")
            pass


    def recv_all(self):
        # Read everything sitting in the OS buffer right now, without blocking.
        out = []
        while True:
            try:
                data, addr = self.sock.recvfrom(2048)
                out.append((data, addr))
            except BlockingIOError:
                # Nothing more to read - normal.
                break
        return out

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass
