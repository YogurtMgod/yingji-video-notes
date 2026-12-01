import json
import httpx
import pytest
from backend.providers import call_model, validate_base, ProviderError
from backend.storage import DEFAULTS


@pytest.mark.parametrize('protocol,path,header,response', [
    ('openai','/v1/chat/completions','authorization',{'choices':[{'message':{'content':'ok'},'finish_reason':'stop'}]}),
    ('compatible','/v1/chat/completions','authorization',{'choices':[{'message':{'content':'ok'}}]}),
    ('anthropic','/v1/messages','x-api-key',{'content':[{'type':'text','text':'ok'}], 'stop_reason':'end_turn'}),
    ('gemini','/v1/models/test-model:generateContent','x-goog-api-key',{'candidates':[{'content':{'parts':[{'text':'ok'}]},'finishReason':'STOP'}]}),
])
def test_protocols(monkeypatch,protocol,path,header,response):
    real_client = httpx.Client
    seen=[]
    def handler(request):
        seen.append(request)
        assert request.url.path == path
        assert header in request.headers
        data=json.loads(request.content)
        if protocol == 'openai': assert 'max_completion_tokens' in data
        if protocol == 'compatible': assert 'max_tokens' in data
        return httpx.Response(200,json=response)
    monkeypatch.setattr(httpx,'Client',lambda **kw:real_client(transport=httpx.MockTransport(handler)))
    config={**DEFAULTS,'provider':protocol,'base_url':'https://example.org/v1','model':'test-model','api_key':'unit-test-only'}
    assert call_model(config,'system','prompt') == 'ok'
    assert len(seen) == 1


def test_provider_error_does_not_echo_remote_secrets(monkeypatch):
    real_client=httpx.Client
    monkeypatch.setattr(httpx,'Client',lambda **kw:real_client(transport=httpx.MockTransport(lambda _:httpx.Response(401,json={'error':'do-not-echo-this-test-value'}))))
    with pytest.raises(ProviderError) as exc:
        call_model({**DEFAULTS,'model':'test','api_key':'unit-test-only'},'s','p')
    assert 'do-not-echo' not in str(exc.value)
    assert '401' in str(exc.value)


def test_truncation_is_not_reported_as_success(monkeypatch):
    real_client=httpx.Client
    monkeypatch.setattr(httpx,'Client',lambda **kw:real_client(transport=httpx.MockTransport(lambda _:httpx.Response(200,json={'choices':[{'message':{'content':'incomplete'},'finish_reason':'length'}]}))))
    with pytest.raises(ProviderError, match='上限'):
        call_model({**DEFAULTS,'model':'test','api_key':'unit-test-only'},'s','p')


@pytest.mark.parametrize('url',['http://example.com/v1','https://user:pass@example.com','https://example.com?key=test'])
def test_invalid_base(url):
    with pytest.raises(ValueError):validate_base(url)


def test_local_model_url():
    assert validate_base('http://127.0.0.1:11434/v1/') == 'http://127.0.0.1:11434/v1'


@pytest.mark.parametrize('base,model,standard', [
    ('https://api.deepseek.com', 'deepseek-v4-flash', True),
    ('https://api.deepseek.com/v1', 'deepseek-v4-pro', True),
    ('https://api.deepseek.com', 'deepseek-reasoner', False),
    ('https://example.org/v1', 'deepseek-v4-flash', False),
])
def test_deepseek_notes_keep_output_budget_for_answer(monkeypatch, base, model, standard):
    import backend.providers as providers
    def request(url, headers, payload, event):
        assert payload['max_tokens'] == 6000
        assert (payload.get('thinking') == {'type': 'disabled'}) is standard
        return {'choices': [{'message': {'content': 'ok'}, 'finish_reason': 'stop'}]}
    monkeypatch.setattr(providers, 'request_json', request)
    assert call_model({**DEFAULTS, 'provider': 'compatible', 'base_url': base,
        'model': model, 'api_key': 'synthetic-unit-test-only'}, 's', 'p') == 'ok'
