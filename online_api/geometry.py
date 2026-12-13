"""Run the original openSpec geometry models in their installed model environment."""
import json
import sys
from online_api.warm_worker import _run_geometry


def main():
    payload = json.load(sys.stdin)
    output = _run_geometry({**payload, 'device': 'cpu'})
    output['model'] = 'openSpec Equiformer-v3'
    print('OMS_RESULT_V1:' + json.dumps(output), flush=True)


if __name__ == '__main__': main()
