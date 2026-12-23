import json

import requests


def response(status=200, body=None):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(body).encode() if body is not None else b''
    return result
