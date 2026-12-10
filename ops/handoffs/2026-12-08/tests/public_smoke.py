"""Operator-run HTTPS regression, from the console container. Uses one session and revokes it."""
import http.client
import pathlib
import re
import urllib.parse

host = "router.launchcollective.org"
c = http.client.HTTPSConnection(host, timeout=20)
def request(method, path, fields=None, cookie=""):
    headers = {"Origin": "https://" + host, "Content-Type": "application/x-www-form-urlencoded", "Cookie": cookie}
    c.request(method, path, urllib.parse.urlencode(fields) if fields else None, headers)
    response = c.getresponse()
    return response.status, response.headers, response.read().decode()
paths = ["/", "/providers", "/models", "/clients", "/observability", "/catalog", "/review"]
for path in paths:
    assert request("GET", path)[0] == 303, path
status, headers, page = request("GET", "/login")
assert status == 200 and headers["Referrer-Policy"] == "same-origin" and "current-password" in page
assert request("POST","/login",{"username":"form-check","password":"deliberately-invalid"})[0] == 401
status, headers, _ = request("POST","/login",{"username":"jordan","password":pathlib.Path("/data/initial-password").read_text().strip()})
assert status == 303
cookie = headers["Set-Cookie"].split(";")[0]
status, _, page = request("GET","/",cookie=cookie)
assert status == 200 and "Router dashboard" in page
csrf = re.search('name=csrf value="([^"]+)',page)[1]
try:
    for path, marker in [("/providers","Configured routes"),("/models?provider=groq","groq"),("/models?q=definitely-absent-model","0 matching routes"),("/clients","hermes"),("/observability","grafana.launchcollective.org"),("/catalog?provider=mistral","Mistral"),("/review?provider=mistral","Authenticated listing")]:
        status, _, body = request("GET",path,cookie=cookie)
        assert status == 200 and marker.casefold() in body.casefold(), path
    assert request("POST","/providers/probe",{"csrf":"invalid"},cookie)[0] == 403
    assert request("POST","/logout",{"csrf":"invalid"},cookie)[0] == 403
finally:
    assert request("POST","/logout",{"csrf":csrf},cookie)[0] == 303
assert request("GET","/",cookie=cookie)[0] == 303
print("PASS: HTTPS login, protected pages, provider and logout CSRF checks, session revocation")
