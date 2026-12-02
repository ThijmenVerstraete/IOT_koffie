import paho.mqtt.client as paho

def on_connect(client, userdata, flags, reason_code, properties):
    print('CONNACK received: %s' % (reason_code))

client = paho.Client(paho.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.connect('0.0.0.0', 1883)