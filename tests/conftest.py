import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

os.environ["BRONCHECKER_ALLOW_PRIVATE"] = "1"  # tests praten met een lokale server

ARTICLE_NL = """<html><head><title>Fietsen in Amsterdam</title></head><body><nav>Menu Home Contact</nav><article>
<h1>Fietsen in Amsterdam</h1>
<p>Amsterdam telt ongeveer 880.000 inwoners en staat bekend als fietsstad. In 2022 werden er in de stad
meer dan 500.000 fietsen geteld. De gemeente investeert jaarlijks miljoenen euro's in nieuwe fietspaden.</p>
<p>Het Vondelpark is het bekendste park van de stad en trekt miljoenen bezoekers per jaar. Het park werd
geopend in 1865 en ligt dicht bij het centrum. Auto's zijn in het park niet toegestaan.</p>
<p>De fietsenstalling bij Amsterdam Centraal biedt plek aan duizenden fietsen en is een van de grootste
van het land. Veel forenzen combineren de trein met de fiets voor hun dagelijkse reis naar het werk.</p>
</article><footer>Copyright</footer></body></html>"""

SOFT404 = "<html><head><title>Pagina niet gevonden</title></head><body><h1>Oeps</h1><p>Deze pagina bestaat niet meer.</p></body></html>"
THIN = "<html><head><title>App</title></head><body><div id='root'></div><script>load()</script></body></html>"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = self.path
        if p == "/artikel":
            self._send(200, ARTICLE_NL.encode())
        elif p == "/weg":
            self._send(404, b"nope")
        elif p == "/soft":
            self._send(200, SOFT404.encode())
        elif p == "/dun":
            self._send(200, THIN.encode())
        elif p == "/verboden":
            self._send(403, b"forbidden")
        elif p == "/kapot":
            self._send(500, b"boom")
        elif p == "/oud":
            self._send(301, headers={"Location": "/artikel"})
        elif p == "/lus":
            self._send(302, headers={"Location": "/lus"})
        elif p == "/naar-home":
            self._send(302, headers={"Location": "/"})
        elif p == "/":
            self._send(200, b"<html><head><title>Home</title></head><body>" + b"welkom " * 60 + b"</body></html>")
        elif p == "/tekst.txt":
            self._send(200, ("Dit is platte tekst over de Eiffeltoren. " * 10).encode(), ctype="text/plain")
        else:
            self._send(404)


@pytest.fixture(scope="session")
def server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
