"""Check entered test credentials without starting the app or opening its database."""

import json
import logging
import os
from pathlib import Path
import sys
from threading import Timer


CHECK_MESSAGES = {
    'ok': '验证通过',
    'auth': '鉴权失败，请检查 Key 是否正确或已失效',
    'balance': '账户余额不足',
    'permission': '权限验证失败，请检查服务类型、IP 白名单或签名设置',
    'quota': '已达到服务配额上限',
    'rate_limit': '请求受到频率限制，请稍后重试',
    'model_request': '模型请求被拒绝，请检查本地 DeepSeek 模型配置',
    'unavailable': '服务暂时不可用，请稍后重试',
    'timeout': '连接或等待响应超时',
    'network': '无法连接，请检查网络或代理设置',
    'invalid_response': '返回了无法识别的响应',
    'rejected': '服务拒绝了测试请求，请检查 Key 和服务配置',
}


def http_failure(status: int) -> str:
    if status >= 500:
        return 'unavailable'
    return {401: 'auth', 402: 'balance', 403: 'permission', 408: 'timeout',
            429: 'rate_limit'}.get(status, 'rejected')


def check_deepseek(client, key: str) -> str:
    from app.provider_settings import DEEPSEEK_BASE_URL, deepseek_model

    response = client.post(f'{DEEPSEEK_BASE_URL}/chat/completions',
                           headers={'Authorization': f'Bearer {key}'}, json={
        'model': deepseek_model(),
        'messages': [{'role': 'user', 'content': 'Reply with exactly this JSON object: {"ok":true}'}],
        'response_format': {'type': 'json_object'},
        'thinking': {'type': 'disabled'},
        'max_tokens': 16,
        'stream': False,
    })
    if response.status_code in (400, 404, 422):
        return 'model_request'
    if response.status_code != 200:
        return http_failure(response.status_code)
    try:
        reply = json.loads(response.json()['choices'][0]['message']['content'])
    except (ValueError, KeyError, IndexError, TypeError):
        return 'invalid_response'
    return 'ok' if isinstance(reply, dict) else 'invalid_response'


def check_amap(client, key: str) -> str:
    from app.provider_settings import AMAP_BASE_URL

    response = client.get(f'{AMAP_BASE_URL}/v3/place/text', params={
        'key': key, 'keywords': '越秀公园', 'city': '440100', 'citylimit': 'true',
        'offset': 1, 'page': 1, 'extensions': 'base', 'output': 'JSON',
    })
    if response.status_code != 200:
        return http_failure(response.status_code)
    data = response.json()
    if not isinstance(data, dict):
        return 'invalid_response'
    code = str(data.get('infocode', ''))
    if str(data.get('status')) == '1' and code == '10000':
        return 'ok' if isinstance(data.get('pois'), list) else 'invalid_response'
    if code in ('10001', '10013'):
        return 'auth'
    if code in ('10002', '10005', '10006', '10007', '10008', '10009', '10012', '10041', '40002'):
        return 'permission'
    if code in ('10003', '10010', '10044'):
        return 'quota'
    if code in ('10004', '10014', '10015', '10019', '10020', '10021'):
        return 'rate_limit'
    if code == '40000':
        return 'balance'
    if code in ('10016', '10017'):
        return 'unavailable'
    return 'rejected'


def check_keys(client, credentials: tuple[str, str]) -> list[str]:
    import httpx

    outcomes = []
    for key, check in zip(credentials, (check_deepseek, check_amap)):
        if not key:
            outcomes.append('skipped')
            continue
        try:
            outcomes.append(check(client, key))
        except httpx.TimeoutException:
            outcomes.append('timeout')
        except (httpx.HTTPError, httpx.InvalidURL):
            outcomes.append('network')
        except ValueError:
            outcomes.append('invalid_response')
    return outcomes


def main() -> None:
    import httpx
    from dotenv import load_dotenv

    credentials = json.load(sys.stdin)
    load_dotenv(Path(__file__).resolve().parents[1] / 'backend/.env', override=False)
    # AMap includes the Key in the URL. Only allowlisted outcome codes leave this process.
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    # Bound the whole check as well as individual HTTPX I/O operations.
    watchdog = Timer(25, os._exit, args=(2,))
    watchdog.daemon = True
    watchdog.start()
    try:
        with httpx.Client(timeout=httpx.Timeout(10, connect=4), follow_redirects=False) as client:
            print(json.dumps(check_keys(client, credentials)), flush=True)
    finally:
        watchdog.cancel()


if __name__ == '__main__':
    main()
