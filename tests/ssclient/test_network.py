import pytest

from ssclient.network.network import NetworkService
from ssclient.network.network_id import NetworkId
from ssclient.task_entities import TaskState
from tests.conftest import FakeRequest, task_response

NETWORKS_PATH = 'api/v1/networks/isolated'
NETWORK_PATH = '{path}/l1n3'.format(path=NETWORKS_PATH)
TAGS_PATH = '{path}/tags'.format(path=NETWORK_PATH)

# Маршрут publisher'а — `l{location_id}n{network_id}`: части обязательны, порядок закреплён,
# перепутанные местами части (`n1l3`) — мусор.
ID_FORMATS = (
    ('l1n3', 'l1n3'),
    ('l12n345', 'l12n345'),
    ('n1l3', None),
    ('l1n', None),
    ('ln3', None),
    ('l1e3', None),
    ('l1n3x', None),
    ('garbage', None),
    ('', None),
)

NETWORK_ENTITY = {
    'id': 'l1n3',
    'location_id': 'l1',
    'name': 'internal',
    'description': 'office',
}


def _network_id(raw_id: str) -> NetworkId:
    network_id = NetworkId.try_parse(raw_id)
    assert network_id is not None
    return network_id


@pytest.mark.parametrize('raw_id,expected_value', ID_FORMATS)
def test_composite_id_is_parsed_only_in_publisher_format(raw_id, expected_value):
    network_id = NetworkId.try_parse(raw_id)

    if expected_value is None:
        assert network_id is None
    else:
        assert network_id is not None
        assert network_id.value == expected_value


async def test_get_reads_network_by_composite_id(fake_http_client):
    fake_http_client.on('GET', NETWORK_PATH, {'isolated_network': NETWORK_ENTITY})

    network = await NetworkService(fake_http_client).get(_network_id('l1n3'))

    assert fake_http_client.paths('GET') == [NETWORK_PATH]
    assert network == NETWORK_ENTITY


async def test_update_puts_name_and_description_and_unwraps_the_network(fake_http_client):
    fake_http_client.on('PUT', NETWORK_PATH, {'isolated_network': NETWORK_ENTITY})

    network = await NetworkService(fake_http_client).update(
        _network_id('l1n3'), name='internal', description='office',
    )

    assert fake_http_client.requests == [FakeRequest('PUT', NETWORK_PATH, {
        'name': 'internal',
        'description': 'office',
    })]
    # Правка отвечает самой сетью — той же обёрткой, что и чтение: разбирать ответ
    # одной сущности двумя способами скрипту не нужно.
    assert network == NETWORK_ENTITY


async def test_delete_asks_the_publisher_for_the_reference_to_the_task(fake_http_client):
    # Без `return_task=true` ответ удаления пуст, и `--wait` нечего ждать.
    expected_path = '{path}?return_task=true'.format(path=NETWORK_PATH)
    fake_http_client.on('DELETE', expected_path, {'task_id': 'l1t345'})

    task_wrap = await NetworkService(fake_http_client).delete(_network_id('l1n3'))

    assert fake_http_client.requests == [FakeRequest('DELETE', expected_path)]
    assert task_wrap == {'task_id': 'l1t345'}


async def test_delete_with_wait_polls_the_task_of_the_deletion(fake_http_client):
    expected_path = '{path}?return_task=true'.format(path=NETWORK_PATH)
    fake_http_client.on('DELETE', expected_path, {'task_id': 'l1t345'})
    fake_http_client.on('GET', 'api/v1/tasks/l1t345', task_response('l1t345', TaskState.completed))

    task_wrap = await NetworkService(fake_http_client).delete(_network_id('l1n3'), wait=True)

    assert fake_http_client.paths('GET') == ['api/v1/tasks/l1t345']
    assert task_wrap is None


async def test_create_with_wait_reads_network_addressed_by_task_resources(fake_http_client):
    fake_http_client.on('POST', NETWORKS_PATH, {'task_id': 'l1t345'})
    fake_http_client.on(
        'GET', 'api/v1/tasks/l1t345',
        task_response('l1t345', TaskState.completed, resources=[('network', 'l1n9')]),
    )
    fake_http_client.on(
        'GET', '{path}/l1n9'.format(path=NETWORKS_PATH), {'isolated_network': NETWORK_ENTITY},
    )

    network = await NetworkService(fake_http_client).create(
        location_id='l1',
        name='internal',
        description='office',
        network_prefix='10.0.0.0',
        mask=24,
        wait=True,
    )

    # Id созданной сети приходит из resources[] строкой контракта, а не доменным типом:
    # чтение по нему обязано остаться доступным изнутри сервиса.
    assert fake_http_client.paths('GET') == ['api/v1/tasks/l1t345', '{path}/l1n9'.format(
        path=NETWORKS_PATH,
    )]
    assert network == NETWORK_ENTITY


async def test_delete_tag_percent_encodes_name_in_path(fake_http_client):
    # Тег — последний сегмент пути (`tags/{**tag}`), publisher декодирует его сам:
    # незакодированный разделитель увёл бы удаление на чужой маршрут.
    expected_path = '{tags_path}/team%2Fprod'.format(tags_path=TAGS_PATH)
    fake_http_client.on('DELETE', expected_path, None)

    await NetworkService(fake_http_client).tags(_network_id('l1n3')).delete('team/prod')

    assert fake_http_client.requests == [FakeRequest('DELETE', expected_path)]


async def test_tags_send_the_same_paths_as_before_migration(fake_http_client):
    fake_http_client.on('POST', TAGS_PATH, {'value': 'prod'})
    fake_http_client.on('DELETE', '{path}/prod'.format(path=TAGS_PATH), None)
    tag_service = NetworkService(fake_http_client).tags(_network_id('l1n3'))

    await tag_service.create(name='prod')
    await tag_service.delete('prod')

    assert fake_http_client.requests == [
        FakeRequest('POST', TAGS_PATH, {'value': 'prod'}),
        FakeRequest('DELETE', '{path}/prod'.format(path=TAGS_PATH)),
    ]


PUBLIC_NETWORKS_PATH = 'api/v1/networks/public'
PUBLIC_NETWORK_PATH = '{path}/l1n5'.format(path=PUBLIC_NETWORKS_PATH)
PUBLIC_TAGS_PATH = '{path}/tags'.format(path=PUBLIC_NETWORK_PATH)

# Форма `VstackPublicNetwork` контракта целиком: сервис снимает конверт ответа
# и отдаёт сущность как есть.
PUBLIC_NETWORK_ENTITY = {
    'id': 'l1n5',
    'location_id': 'l1',
    'network_type': 'public',
    'name': 'web',
    'description': 'frontends',
    'network_prefix': '203.0.113.8',
    'mask': 29,
    'prefix_length': 29,
    'gateway': '203.0.113.9',
    'server_ids': ['l1s2'],
    'gateway_ids': [],
    'used_ips': ['203.0.113.10'],
    'state': 'ready',
    'created': '2026-11-01T10:00:00Z',
    'tags': ['prod'],
}


async def test_public_list_unwraps_the_public_networks_of_the_project(fake_http_client):
    fake_http_client.on('GET', PUBLIC_NETWORKS_PATH, {'public_networks': [PUBLIC_NETWORK_ENTITY]})

    networks = await NetworkService(fake_http_client).public().list()

    assert fake_http_client.paths('GET') == [PUBLIC_NETWORKS_PATH]
    assert networks == [PUBLIC_NETWORK_ENTITY]


async def test_public_get_reads_network_by_composite_id(fake_http_client):
    fake_http_client.on('GET', PUBLIC_NETWORK_PATH, {'public_network': PUBLIC_NETWORK_ENTITY})

    network = await NetworkService(fake_http_client).public().get(_network_id('l1n5'))

    assert fake_http_client.paths('GET') == [PUBLIC_NETWORK_PATH]
    assert network == PUBLIC_NETWORK_ENTITY


_PUBLIC_ORDER = {'location_id': 'l1', 'prefix_length': 29, 'name': 'web'}


# Тип кластера и описание необязательны: незаданные на провод не уходят —
# без типа publisher берёт сеть пула любого типа локации.
@pytest.mark.parametrize('optional_fields', (
    {},
    {'cluster_type_id': 2, 'description': 'frontends'},
))
async def test_public_create_posts_only_the_given_fields_and_returns_the_task(
    fake_http_client, optional_fields,
):
    fake_http_client.on('POST', PUBLIC_NETWORKS_PATH, {'task_id': 'l1t345'})

    task_wrap = await NetworkService(fake_http_client).public().create(
        location_id='l1', prefix_length=29, name='web', **optional_fields,
    )

    assert fake_http_client.requests == [
        FakeRequest('POST', PUBLIC_NETWORKS_PATH, dict(_PUBLIC_ORDER, **optional_fields)),
    ]
    assert task_wrap == {'task_id': 'l1t345'}


async def test_public_create_with_wait_reads_network_addressed_by_task_resources(fake_http_client):
    fake_http_client.on('POST', PUBLIC_NETWORKS_PATH, {'task_id': 'l1t345'})
    fake_http_client.on(
        'GET', 'api/v1/tasks/l1t345',
        task_response('l1t345', TaskState.completed, resources=[('network', 'l1n5')]),
    )
    fake_http_client.on('GET', PUBLIC_NETWORK_PATH, {'public_network': PUBLIC_NETWORK_ENTITY})

    network = await NetworkService(fake_http_client).public().create(
        location_id='l1', prefix_length=29, name='web', wait=True,
    )

    # Созданная сеть читается маршрутом публичных сетей, а не изолированных.
    assert fake_http_client.paths('GET') == ['api/v1/tasks/l1t345', PUBLIC_NETWORK_PATH]
    assert network == PUBLIC_NETWORK_ENTITY


async def test_public_delete_asks_the_publisher_for_the_reference_to_the_task(fake_http_client):
    expected_path = '{path}?return_task=true'.format(path=PUBLIC_NETWORK_PATH)
    fake_http_client.on('DELETE', expected_path, {'task_id': 'l1t345'})
    fake_http_client.on('GET', 'api/v1/tasks/l1t345', task_response('l1t345', TaskState.completed))
    public_service = NetworkService(fake_http_client).public()

    task_wrap = await public_service.delete(_network_id('l1n5'))
    waited = await public_service.delete(_network_id('l1n5'), wait=True)

    assert task_wrap == {'task_id': 'l1t345'}
    assert waited is None
    assert fake_http_client.paths('DELETE') == [expected_path, expected_path]
    assert fake_http_client.paths('GET') == ['api/v1/tasks/l1t345']


async def test_public_tags_use_the_route_of_the_public_network(fake_http_client):
    fake_http_client.on('POST', PUBLIC_TAGS_PATH, {'value': 'team/prod'})
    fake_http_client.on('DELETE', '{path}/team%2Fprod'.format(path=PUBLIC_TAGS_PATH), None)
    tag_service = NetworkService(fake_http_client).public().tags(_network_id('l1n5'))

    await tag_service.create(name='team/prod')
    await tag_service.delete('team/prod')

    assert fake_http_client.requests == [
        FakeRequest('POST', PUBLIC_TAGS_PATH, {'value': 'team/prod'}),
        FakeRequest('DELETE', '{path}/team%2Fprod'.format(path=PUBLIC_TAGS_PATH)),
    ]
