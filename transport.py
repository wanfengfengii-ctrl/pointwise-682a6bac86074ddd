import json
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler
from urllib.parse import quote, unquote, urlsplit


SQLITE_MAX_INTEGER = 2**63 - 1


class ApiError(Exception):
    def __init__(self, status, error, message, **details):
        super().__init__(message)
        self.status = status
        self.body = {'error': error, 'message': message, **details}


class TransportError(Exception):
    pass


def identifier(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ApiError(422, 'invalid_field', f'{field} must be a nonempty string')
    try:
        value.encode('utf-8')
    except UnicodeError as error:
        raise ApiError(422, 'invalid_field', f'{field} must be valid Unicode') from error
    return value


def positive_integer(value, field):
    if type(value) is not int or not 1 <= value <= SQLITE_MAX_INTEGER:
        raise ApiError(422, 'invalid_field', f'{field} must be a positive integer')
    return value


def api_path(*segments):
    return '/' + '/'.join(quote(str(segment), safe='') for segment in segments)


def loopback_address(base_url):
    parts = urlsplit(base_url)
    if (parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost')
            or parts.username is not None or parts.password is not None
            or parts.path not in ('', '/') or parts.query or parts.fragment):
        raise ValueError('expected a loopback HTTP origin')
    return parts.hostname, parts.port or 80


def request_json(base_url, method, path, body=None):
    host, port = loopback_address(base_url)
    connection = HTTPConnection(host, port, timeout=3)
    try:
        headers = {'Accept': 'application/json'}
        data = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        connection.request(method, path, data, headers)
        response = connection.getresponse()
        value = json.loads(response.read())
        if not isinstance(value, dict):
            raise TransportError('expected a JSON object in the reply')
        return response.status, value
    except (OSError, HTTPException, ValueError) as error:
        raise TransportError(f'no usable HTTP reply for {method} {path}') from error
    finally:
        connection.close()


class JsonHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle_json()

    def do_POST(self):
        self._handle_json()

    def _handle_json(self):
        try:
            path = urlsplit(self.path).path
            segments = tuple(unquote(part) for part in path[1:].split('/'))
            body = self._read_object() if self.command == 'POST' else {}
            reply = self.route(self.command, segments, body)
        except ApiError as error:
            reply = (error.status, error.body)
        if reply is None:
            self.close_connection = True
            return
        status, value = reply
        data = json.dumps(value, ensure_ascii=False).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _read_object(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0:
                raise ValueError('missing request body')
            body = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError) as error:
            raise ApiError(400, 'invalid_json', 'expected a JSON object') from error
        if not isinstance(body, dict):
            raise ApiError(400, 'invalid_json', 'expected a JSON object')
        return body

    def route(self, method, segments, body):
        raise ApiError(404, 'unknown_route', 'unknown route')

    def log_message(self, format, *args):
        # Business evidence is returned as JSON and inspected by callers.
        return
