"""Starts everything: Flask app + routes (api.py), database (handlers.py), MQTT (mqtt_client.py)."""
from flask import Flask

import api
import handlers
import mqtt_client

app = Flask(__name__)
app.register_blueprint(api.bp)

handlers.init_db()
# MQTT messages from the board are passed on to the handler.
# Do not run Flask with debug=True/reloader: it would start the MQTT client twice.
mqtt_client.start(handlers.handle_sensor_message)

if __name__ == "__main__":
    # eerst: openssl req -x509 -newkey rsa:4096 -keyout key.pem -out cert.pem -days 365 -nodes
    app.run(ssl_context=("cert.pem", "key.pem"))
