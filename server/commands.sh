flask run --cert=cert.pem --key=key.pem

openssl req -x509 -newkey rsa:4096 -keyout key.pem -out cert.pem -days 365 -nodes

cloudflared tunnel --url https://localhost:5000 --no-tls-verify --edge-ip-version 4