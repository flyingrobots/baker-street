"""Answer one examination commission through the OpenAI Responses API."""

import http.client
import json
import os
import re
import sys

from .examination_process import REQUEST_LIMIT, ExaminationError, decode

MAX_PROVIDER_BYTES = 256 * 1024
MAX_OUTPUT_TOKENS = 3000
MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}')


def provider_request(request, model):
    if (not isinstance(request, dict) or request.get('protocol') != 'baker-street/examination-1'
            or not isinstance(request.get('instructions'), str)):
        raise ExaminationError('The commission does not use the supported adapter contract.')
    material = {key: value for key, value in request.items() if key != 'instructions'}
    return {
        'model': model,
        'instructions': request['instructions'],
        'input': json.dumps(material, ensure_ascii=True),
        'max_output_tokens': MAX_OUTPUT_TOKENS,
        'text': {'format': {'type': 'json_object'}},
        'store': False,
        'tools': [],
    }


def provider_response(record):
    if not isinstance(record, dict) or record.get('status') != 'completed':
        raise ExaminationError('The provider did not complete its answer.')
    try:
        parts = []
        for item in record['output']:
            if item['type'] == 'reasoning':
                continue
            if item['type'] != 'message' or item['role'] != 'assistant':
                raise ExaminationError('The provider returned a non-testimony item.')
            for entry in item['content']:
                if entry['type'] != 'output_text':
                    raise ExaminationError('The provider withheld its testimony.')
                parts.append(entry['text'])
        answer = decode(''.join(parts))
    except (KeyError, TypeError) as error:
        raise ExaminationError('The provider returned an inadmissible answer.') from error
    if not isinstance(answer, dict):
        raise ExaminationError('The provider must return one JSON object.')
    return answer


def inquire(request, token, model, connect=http.client.HTTPSConnection):
    """Send a single stateless request, with no redirect and no retry."""
    if not token or not MODEL.fullmatch(model):
        raise ExaminationError('Supply a provider credential and trusted model name.')
    payload = provider_request(request, model)
    connection = connect('api.openai.com', timeout=40)
    try:
        connection.request('POST', '/v1/responses', json.dumps(payload).encode(), {
            'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
        })
        response = connection.getresponse()
        if response.status != 200:
            raise ExaminationError('The provider refused the commission.')
        body = response.read(MAX_PROVIDER_BYTES + 1)
        if len(body) > MAX_PROVIDER_BYTES:
            raise ExaminationError('The provider response exceeds its allowance.')
        return provider_response(decode(body))
    except (OSError, http.client.HTTPException) as error:
        raise ExaminationError('The provider could not be reached.') from error
    finally:
        connection.close()


def main():
    try:
        data = sys.stdin.buffer.read(REQUEST_LIMIT + 1)
        if len(data) > REQUEST_LIMIT:
            raise ExaminationError('The commission exceeds its allowance.')
        result = inquire(decode(data), os.getenv('OPENAI_API_KEY', ''),
                         os.getenv('BAKER_STREET_MODEL', ''))
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except (OSError, ValueError):
        print('The Responses adapter could not complete its commission.', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
