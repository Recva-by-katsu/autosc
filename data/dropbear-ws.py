#!/usr/bin/env python3
import socket
import threading
import select
import sys
import getopt
import os
import shutil
import time

# Listen
LISTENING_ADDR = '0.0.0.0'
if sys.argv[1:] and sys.argv[1].isdigit():
    LISTENING_PORT = int(sys.argv[1])
else:
    LISTENING_PORT = 2095

# Pass
PASS = ''

# CONST
BUFLEN = 4096 * 4
TIMEOUT = 300
# Client that connects but never sends its request must not hold a socket forever.
HANDSHAKE_TIMEOUT = 30
# katsu-limit counts IPs per account, but SSH only sees 127.0.0.1. Each open
# connection leaves a file here, <target port>-<our port>, holding the client IP.
CLIENTS_DIR = os.path.join(os.environ.get('KATSU_WS_DIR', '/run/katsutun-ws'), str(LISTENING_PORT))
# Only nginx sets this header itself; anywhere else the client could fake it.
TRUST_X_REAL_IP = False
DEFAULT_HOST = '127.0.0.1:109'
ALLOWED_HOSTS = ('127.0.0.1', 'localhost')
ALLOWED_PORTS = (22, 69, 109, 110, 143, 50000)
RESPONSE = (
    'HTTP/1.1 101 WebSocket <font color="red">KatsuTun Premium</font>\r\n'
    'Content-Length: 104857600000\r\n\r\n'
)


class Server(threading.Thread):
    def __init__(self, host, port):
        threading.Thread.__init__(self)
        self.running = False
        self.host = host
        self.port = int(port)
        self.threads = []
        self.threadsLock = threading.Lock()
        self.logLock = threading.Lock()

    def run(self):
        self.soc = socket.socket(socket.AF_INET)
        self.soc.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.soc.settimeout(2)
        self.soc.bind((self.host, self.port))
        self.soc.listen(128)
        self.running = True

        try:
            while self.running:
                try:
                    c, addr = self.soc.accept()
                    c.setblocking(True)
                except socket.timeout:
                    continue
                except OSError as e:
                    # EMFILE, ECONNABORTED, ...: one failed accept must not end
                    # the service. Back off so finished connections free sockets.
                    self.printLog('accept error: ' + str(e))
                    time.sleep(0.5)
                    continue

                conn = ConnectionHandler(c, self, addr)
                self.addConn(conn)
                try:
                    conn.start()
                except RuntimeError as e:
                    self.printLog('thread error: ' + str(e))
                    self.removeConn(conn)
                    conn.close()
        finally:
            self.running = False
            self.soc.close()

    def printLog(self, log):
        with self.logLock:
            print(log)

    def addConn(self, conn):
        with self.threadsLock:
            if self.running:
                self.threads.append(conn)

    def removeConn(self, conn):
        with self.threadsLock:
            if conn in self.threads:
                self.threads.remove(conn)

    def close(self):
        with self.threadsLock:
            self.running = False
            for c in list(self.threads):
                c.close()


class ConnectionHandler(threading.Thread):
    def __init__(self, socClient, server, addr):
        threading.Thread.__init__(self)
        self.clientClosed = False
        self.targetClosed = True
        self.client = socClient
        self.client_buffer = ''
        self.server = server
        self.addr = addr
        self.client_ip = ''
        self.client_file = None
        self.method = None
        self.log = 'Connection: ' + str(addr)

    @staticmethod
    def closeSocket(soc):
        # shutdown() fails on an unconnected socket; close() must still run.
        try:
            soc.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        soc.close()

    def close(self):
        if not self.clientClosed:
            self.clientClosed = True
            self.closeSocket(self.client)
        if not self.targetClosed:
            self.targetClosed = True
            self.closeSocket(self.target)
        if self.client_file:
            try:
                os.unlink(self.client_file)
            except OSError:
                pass
            self.client_file = None

    def findClientIP(self):
        # Sets client_ip; strips the PROXY line that stunnel sends first.
        if self.addr[0] != '127.0.0.1':
            self.client_ip = self.addr[0]
        elif self.client_buffer.startswith('PROXY '):
            line, _, self.client_buffer = self.client_buffer.partition('\r\n')
            parts = line.split(' ')
            if len(parts) == 6:
                self.client_ip = parts[2]
            if not self.client_buffer:
                self.client_buffer = self.client.recv(BUFLEN).decode('latin-1')
        elif TRUST_X_REAL_IP:
            for line in self.client_buffer.split('\r\n\r\n')[0].split('\r\n')[1:]:
                name, _, value = line.partition(':')
                if name.lower() == 'x-real-ip':
                    self.client_ip = value.strip()
                    break

    def saveClientIP(self):
        if not self.client_ip:
            return
        path = os.path.join(CLIENTS_DIR, '%d-%d' % (self.target.getpeername()[1], self.target.getsockname()[1]))
        try:
            with open(path, 'w') as f:
                f.write(self.client_ip)
            self.client_file = path
        except OSError as e:
            self.server.printLog('client ip not saved: ' + str(e))

    def run(self):
        try:
            self.client.settimeout(HANDSHAKE_TIMEOUT)
            self.client_buffer = self.client.recv(BUFLEN).decode('latin-1')
            if not self.client_buffer:
                return
            self.findClientIP()

            hostPort = self.findHeader(self.client_buffer, 'X-Real-Host')

            if hostPort == '':
                hostPort = DEFAULT_HOST

            split = self.findHeader(self.client_buffer, 'X-Split')

            if split != '':
                self.client.recv(BUFLEN)
            self.client.settimeout(None)

            if hostPort != '':
                passwd = self.findHeader(self.client_buffer, 'X-Pass')
                target = self.parse_target(hostPort)

                if len(PASS) != 0 and passwd != PASS:
                    self.client.send(b'HTTP/1.1 400 WrongPass!\r\n\r\n')
                elif target is not None:
                    self.method_CONNECT(f'{target[0]}:{target[1]}')
                else:
                    self.client.send(b'HTTP/1.1 403 Forbidden!\r\n\r\n')
            else:
                print('- No X-Real-Host!')
                self.client.send(b'HTTP/1.1 400 NoXRealHost!\r\n\r\n')

        except Exception as e:
            self.log += ' - error: ' + str(e)
            self.server.printLog(self.log)
        finally:
            self.close()
            self.server.removeConn(self)

    def parse_target(self, raw_host_port):
        target = (raw_host_port or '').strip() or DEFAULT_HOST
        _, _, default_port = DEFAULT_HOST.partition(':')
        if ':' in target:
            host, port_str = target.rsplit(':', 1)
        else:
            host, port_str = target, default_port
        host = host.strip().lower()
        try:
            port = int(port_str.strip())
        except ValueError:
            return None
        if host not in ALLOWED_HOSTS or port not in ALLOWED_PORTS:
            return None
        return ('127.0.0.1', port)

    def findHeader(self, head, header):
        aux = head.find(header + ': ')

        if aux == -1:
            return ''

        aux = head.find(':', aux)
        head = head[aux + 2:]
        aux = head.find('\r\n')

        if aux == -1:
            return ''

        return head[:aux]

    def connect_target(self, host):
        target = self.parse_target(host)
        if target is None:
            raise ValueError('Forbidden target: ' + str(host))

        self.target = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.targetClosed = False
        self.target.connect(target)

    def method_CONNECT(self, path):
        self.log += ' - CONNECT ' + path

        self.connect_target(path)
        self.saveClientIP()
        self.client.sendall(RESPONSE.encode('latin-1'))
        self.client_buffer = ''

        self.server.printLog(self.log)
        self.doCONNECT()

    def doCONNECT(self):
        socs = [self.client, self.target]
        count = 0
        error = False
        while True:
            count += 1
            (recv, _, err) = select.select(socs, [], socs, 3)
            if err:
                error = True
            if recv:
                for in_ in recv:
                    try:
                        data = in_.recv(BUFLEN)
                        if data:
                            if in_ is self.target:
                                self.client.send(data)
                            else:
                                while data:
                                    byte = self.target.send(data)
                                    data = data[byte:]

                            count = 0
                        else:
                            break
                    except Exception:
                        error = True
                        break
            if count == TIMEOUT:
                error = True
            if error:
                break


def print_usage():
    print('Usage: proxy.py -p <port>')
    print('       proxy.py -b <bindAddr> -p <port>')
    print('       proxy.py -b 0.0.0.0 -p 80')


def parse_args(argv):
    global LISTENING_ADDR
    global LISTENING_PORT

    try:
        opts, args = getopt.getopt(argv, "hb:p:", ["bind=", "port="])
    except getopt.GetoptError:
        print_usage()
        sys.exit(2)
    for opt, arg in opts:
        if opt == '-h':
            print_usage()
            sys.exit()
        elif opt in ("-b", "--bind"):
            LISTENING_ADDR = arg
        elif opt in ("-p", "--port"):
            LISTENING_PORT = int(arg)


def main():
    print("\n:-------PythonProxy-------:\n")
    print("Listening addr: " + LISTENING_ADDR)
    print("Listening port: " + str(LISTENING_PORT) + "\n")
    print(":-------------------------:\n")
    shutil.rmtree(CLIENTS_DIR, ignore_errors=True)
    try:
        os.makedirs(CLIENTS_DIR, exist_ok=True)
    except OSError as e:
        print('client ip disabled: ' + str(e))
    server = Server(LISTENING_ADDR, LISTENING_PORT)
    server.start()
    while True:
        try:
            time.sleep(2)
            if not server.is_alive():
                # Bind failure or crashed listener: exit so systemd restarts us.
                print('Listener stopped, exiting')
                sys.stdout.flush()
                os._exit(1)
        except KeyboardInterrupt:
            print('Stopping...')
            server.close()
            break


if __name__ == '__main__':
    main()
