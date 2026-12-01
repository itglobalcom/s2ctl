import pytest

from ssclient import errors
from ssclient.network.network_id import NetworkId
from ssclient.server.nic import NicService, ProjectNicCreationData, PublicNicCreationData
from ssclient.server.server import ServerApplication, ServerService, VolumeCreationData
from ssclient.server.server_id import ServerId
from ssclient.task_entities import TaskState
from tests.conftest import FakeHttpClient, FakeRequest, task_response

SERVER_ID = ServerId('l2s99')


async def test_create_with_wait_returns_server_addressed_by_task_resources(fake_http_client):
    fake_http_client.on('POST', 'api/v1/servers', {'task_id': 'l2t345'})
    fake_http_client.on(
        'GET', 'api/v1/tasks/l2t345',
        task_response('l2t345', TaskState.completed, resources=[('server', 'l2s99')]),
    )
    fake_http_client.on('GET', 'api/v1/servers/l2s99', {'server': {'id': 'l2s99', 'name': 'srv'}})

    server = await ServerService(fake_http_client).create(
        name='srv',
        location_id='l2',
        image_id='img',
        cpu=1,
        ram_mb=1024,
        volumes=[VolumeCreationData('boot', 10240)],
        networks=[PublicNicCreationData(100)],
        ssh_key_ids=[],
        wait=True,
    )

    assert server['id'] == 'l2s99'
    assert fake_http_client.paths('GET') == ['api/v1/tasks/l2t345', 'api/v1/servers/l2s99']


_ORDER = {
    'name': 'srv',
    'location_id': 'l2',
    'image_id': 'img',
    'cpu': 1,
    'ram_mb': 1024,
    'volumes': [{'name': 'boot', 'size_mb': 10240}],
    'networks': [{'bandwidth_mbps': 100}],
    'ssh_key_ids': [],
}
_BACKUP = {'hour': 3, 'minute': 0, 'weekly': {'keep': 4, 'backup_storage_id': 5, 'weekday': 'sunday'}}


@pytest.mark.parametrize(('backup', 'expected_payload'), [
    (None, _ORDER),
    (_BACKUP, dict(_ORDER, backup=_BACKUP)),
])
async def test_create_sends_the_backup_block_only_when_given(fake_http_client, backup, expected_payload):
    fake_http_client.on('POST', 'api/v1/servers', {'task_id': 'l2t345'})

    await ServerService(fake_http_client).create(
        name='srv',
        location_id='l2',
        image_id='img',
        cpu=1,
        ram_mb=1024,
        volumes=[VolumeCreationData('boot', 10240)],
        networks=[PublicNicCreationData(100)],
        ssh_key_ids=[],
        backup=backup,
    )

    assert fake_http_client.requests == [FakeRequest('POST', 'api/v1/servers', expected_payload)]


# Приложения уходят массивом в порядке заказа; `parameters` — только у приложения,
# которому их задали, а пустой набор приложений не отправляется вовсе.
@pytest.mark.parametrize(('applications', 'expected_payload'), [
    ((), _ORDER),
    (
        (
            ServerApplication('wordpress', {'admin_email': 'me@example.com'}),
            ServerApplication('bot', issue_llm_key=True),
        ),
        dict(_ORDER, applications=[
            {'id': 'wordpress', 'issue_llm_key': False, 'parameters': {'admin_email': 'me@example.com'}},
            {'id': 'bot', 'issue_llm_key': True},
        ]),
    ),
])
async def test_create_sends_the_applications_only_when_given(fake_http_client, applications, expected_payload):
    fake_http_client.on('POST', 'api/v1/servers', {'task_id': 'l2t345'})

    await ServerService(fake_http_client).create(
        name='srv',
        location_id='l2',
        image_id='img',
        cpu=1,
        ram_mb=1024,
        volumes=[VolumeCreationData('boot', 10240)],
        networks=[PublicNicCreationData(100)],
        ssh_key_ids=[],
        applications=applications,
    )

    assert fake_http_client.requests == [FakeRequest('POST', 'api/v1/servers', expected_payload)]


async def test_create_sends_the_interfaces_of_both_kinds_in_the_order_given(fake_http_client):
    fake_http_client.on('POST', 'api/v1/servers', {'task_id': 'l2t345'})

    await ServerService(fake_http_client).create(
        name='srv',
        location_id='l2',
        image_id='img',
        cpu=1,
        ram_mb=1024,
        volumes=[VolumeCreationData('boot', 10240)],
        networks=[
            PublicNicCreationData(100),
            PublicNicCreationData(200, ip_address_count=3),
            ProjectNicCreationData(NetworkId('l1n5')),
            ProjectNicCreationData(NetworkId('l1n5'), ip_addresses=('10.0.0.5', None)),
        ],
        ssh_key_ids=[],
    )

    # Интерфейс общей публичной сети несёт полосу и число адресов, интерфейс сети
    # проекта — сеть и адреса; ключ без значения не отправляется, а `None`
    # на позиции адреса уходит `null` — адрес назначит платформа.
    assert fake_http_client.requests[0].payload['networks'] == [
        {'bandwidth_mbps': 100},
        {'bandwidth_mbps': 200, 'ip_address_count': 3},
        {'network_id': 'l1n5'},
        {'network_id': 'l1n5', 'ip_addresses': ['10.0.0.5', None]},
    ]


async def test_set_configuration_puts_whole_configuration_and_reads_known_server(fake_http_client):
    fake_http_client.on('PUT', 'api/v1/servers/l2s99', {'task_id': 'l2t345'})
    fake_http_client.on('GET', 'api/v1/tasks/l2t345', task_response('l2t345', TaskState.completed))
    fake_http_client.on(
        'GET', 'api/v1/servers/l2s99', {'server': {'id': 'l2s99', 'cpu': 4, 'ram_mb': 8192}},
    )

    server = await ServerService(fake_http_client).set_configuration(
        SERVER_ID, cpu=4, ram_mb=8192, wait=True,
    )

    assert fake_http_client.requests[0] == FakeRequest(
        'PUT', 'api/v1/servers/l2s99', {'cpu': 4, 'ram_mb': 8192},
    )
    assert server['cpu'] == 4
    # id сервера — вход операции, поэтому после задачи читается он, а не resources[].
    assert fake_http_client.paths('GET') == ['api/v1/tasks/l2t345', 'api/v1/servers/l2s99']


async def test_rename_puts_name_subresource_and_returns_task_without_wait(fake_http_client):
    fake_http_client.on('PUT', 'api/v1/servers/l2s99/name', {'task_id': 'l2t346'})

    task_wrap = await ServerService(fake_http_client).rename(SERVER_ID, name='new-name')

    assert fake_http_client.requests == [
        FakeRequest('PUT', 'api/v1/servers/l2s99/name', {'name': 'new-name'}),
    ]
    assert task_wrap == {'task_id': 'l2t346'}


async def test_clone_posts_name_to_clone_subresource_and_returns_task_without_wait(fake_http_client):
    fake_http_client.on('POST', 'api/v1/servers/l2s99/clone', {'task_id': 'l2t348'})

    task_wrap = await ServerService(fake_http_client).clone(SERVER_ID, name='web-2')

    assert fake_http_client.requests == [
        FakeRequest('POST', 'api/v1/servers/l2s99/clone', {'name': 'web-2'}),
    ]
    assert task_wrap == {'task_id': 'l2t348'}


async def test_clone_with_wait_reads_the_clone_named_by_task_resources(fake_http_client):
    fake_http_client.on('POST', 'api/v1/servers/l2s99/clone', {'task_id': 'l2t348'})
    fake_http_client.on(
        'GET', 'api/v1/tasks/l2t348',
        task_response('l2t348', TaskState.completed, resources=[('server', 'l2s100')]),
    )
    fake_http_client.on('GET', 'api/v1/servers/l2s100', {'server': {'id': 'l2s100', 'name': 'web-2'}})

    clone = await ServerService(fake_http_client).clone(SERVER_ID, name='web-2', wait=True)

    # id сервера — вход операции, но читается клон из resources[], а не источник.
    assert clone == {'id': 'l2s100', 'name': 'web-2'}
    assert fake_http_client.paths('GET') == ['api/v1/tasks/l2t348', 'api/v1/servers/l2s100']


async def test_clone_with_wait_refuses_task_that_names_the_source(fake_http_client):
    fake_http_client.on('POST', 'api/v1/servers/l2s99/clone', {'task_id': 'l2t348'})
    fake_http_client.on(
        'GET', 'api/v1/tasks/l2t348',
        task_response('l2t348', TaskState.completed, resources=[('server', 'l2s99')]),
    )

    with pytest.raises(errors.TaskResourceIsSourceError) as exc_info:
        await ServerService(fake_http_client).clone(SERVER_ID, name='web-2', wait=True)

    assert (exc_info.value.task_id, exc_info.value.resource_type, exc_info.value.resource_id) == (
        'l2t348', 'server', 'l2s99',
    )
    assert str(exc_info.value) == "task 'l2t348' names the source server 'l2s99' instead of the new one"
    # Источник за клон не выдаётся: сервер после задачи не читается вовсе.
    assert fake_http_client.paths('GET') == ['api/v1/tasks/l2t348']


async def test_set_configuration_and_update_stay_different_operations(fake_http_client):
    """PUT задаёт конфигурацию целиком, PATCH меняет отдельные поля — разные юзкейсы publisher'а."""
    put_client = fake_http_client
    put_client.on('PUT', 'api/v1/servers/l2s99', {'task_id': 'l2t345'})
    patch_client = FakeHttpClient()
    patch_client.on('PATCH', 'api/v1/servers/l2s99', {'task_id': 'l2t346'})

    await ServerService(put_client).set_configuration(SERVER_ID, cpu=4, ram_mb=8192)
    await ServerService(patch_client).update(SERVER_ID, cpu=4, wait=False)

    assert [request.method for request in put_client.requests] == ['PUT']
    assert [request.method for request in patch_client.requests] == ['PATCH']
    assert patch_client.requests[0].payload == {'cpu': 4}


async def test_nic_update_puts_bandwidth_and_reads_known_nic(fake_http_client):
    fake_http_client.on('PUT', 'api/v1/servers/l2s99/nics/7', {'task_id': 'l2t345'})
    fake_http_client.on('GET', 'api/v1/tasks/l2t345', task_response('l2t345', TaskState.completed))
    fake_http_client.on(
        'GET', 'api/v1/servers/l2s99/nics/7', {'nic': {'id': 7, 'bandwidth_mbps': 200}},
    )

    nic = await NicService(fake_http_client, SERVER_ID).update(7, bandwidth_mbps=200, wait=True)

    assert fake_http_client.requests[0] == FakeRequest(
        'PUT', 'api/v1/servers/l2s99/nics/7', {'bandwidth_mbps': 200},
    )
    assert nic['bandwidth_mbps'] == 200
    assert fake_http_client.paths('GET') == [
        'api/v1/tasks/l2t345', 'api/v1/servers/l2s99/nics/7',
    ]


# Адреса интерфейса — поля той же операции правки: уходят только заданные,
# незаданная полоса не превращается в `null`.
@pytest.mark.parametrize('changes,expected_payload', (
    ({'ip_addresses': ('10.0.0.5', None)}, {'ip_addresses': ['10.0.0.5', None]}),
    ({'ip_address_count': 3}, {'ip_address_count': 3}),
    ({'bandwidth_mbps': 200, 'ip_address_count': 3}, {'bandwidth_mbps': 200, 'ip_address_count': 3}),
))
async def test_nic_update_puts_only_the_given_fields(fake_http_client, changes, expected_payload):
    fake_http_client.on('PUT', 'api/v1/servers/l2s99/nics/7', {'task_id': 'l2t345'})

    task_wrap = await NicService(fake_http_client, SERVER_ID).update(7, **changes)

    assert fake_http_client.requests == [
        FakeRequest('PUT', 'api/v1/servers/l2s99/nics/7', expected_payload),
    ]
    assert task_wrap == {'task_id': 'l2t345'}


async def test_add_nic_with_wait_reads_nic_from_task_resources(fake_http_client):
    fake_http_client.on('POST', 'api/v1/servers/l2s99/nics', {'task_id': 'l2t347'})
    fake_http_client.on(
        'GET', 'api/v1/tasks/l2t347',
        task_response('l2t347', TaskState.completed, resources=[
            ('server', 'l2s99'), ('nic', '7'),
        ]),
    )
    fake_http_client.on('GET', 'api/v1/servers/l2s99/nics/7', {'nic': {'id': 7}})

    nic = await NicService(fake_http_client, SERVER_ID).create(
        network_id=NetworkId('l1n3'), bandwidth=None, wait=True,
    )

    # Интерфейс берётся по типу ресурса, а не по первой записи `resources[]`.
    assert fake_http_client.paths('GET') == [
        'api/v1/tasks/l2t347', 'api/v1/servers/l2s99/nics/7',
    ]
    assert nic == {'id': 7}


@pytest.mark.parametrize('network_id,expected_field', (
    (NetworkId('l1n3'), 'l1n3'),
    # Сеть у интерфейса необязательна: без неё publisher подключает публичную,
    # и на проводе обязан остаться `null`, а не отсутствующее поле.
    (None, None),
))
async def test_add_nic_sends_network_id_as_contract_string(
    fake_http_client, network_id, expected_field,
):
    fake_http_client.on('POST', 'api/v1/servers/l2s99/nics', {'task_id': 'l2t345'})

    await NicService(fake_http_client, SERVER_ID).create(network_id=network_id, bandwidth=100)

    assert fake_http_client.requests == [FakeRequest('POST', 'api/v1/servers/l2s99/nics', {
        'network_id': expected_field,
        'bandwidth_mbps': 100,
    })]


# Адреса — у интерфейса сети проекта списком, у общей публичной сети числом;
# `network_id` и `bandwidth_mbps` остаются на проводе и пустыми, как без адресов.
@pytest.mark.parametrize('network_id,bandwidth,addresses,expected_payload', (
    (
        NetworkId('l1n3'), None, {'ip_addresses': ('10.0.0.5', None)},
        {'network_id': 'l1n3', 'bandwidth_mbps': None, 'ip_addresses': ['10.0.0.5', None]},
    ),
    (
        None, 100, {'ip_address_count': 2},
        {'network_id': None, 'bandwidth_mbps': 100, 'ip_address_count': 2},
    ),
))
async def test_add_nic_sends_the_addresses_of_the_interface(
    fake_http_client, network_id, bandwidth, addresses, expected_payload,
):
    fake_http_client.on('POST', 'api/v1/servers/l2s99/nics', {'task_id': 'l2t345'})

    await NicService(fake_http_client, SERVER_ID).create(
        network_id=network_id, bandwidth=bandwidth, **addresses,
    )

    assert fake_http_client.requests == [
        FakeRequest('POST', 'api/v1/servers/l2s99/nics', expected_payload),
    ]


# Ссылку на задачу удаления publisher отдаёт только по `return_task=true`: без него
# ответ пуст, и дождаться удаления скрипту нечем. У сервера id задачи приходит
# в форме без части локации (`lt{id}`) — реестр форматов её принимает.
async def test_delete_asks_the_publisher_for_the_reference_to_the_task(fake_http_client):
    expected_path = 'api/v1/servers/l2s99?return_task=true'
    fake_http_client.on('DELETE', expected_path, {'task_id': 'lt345'})

    task_wrap = await ServerService(fake_http_client).delete(SERVER_ID)

    assert fake_http_client.requests == [FakeRequest('DELETE', expected_path)]
    assert task_wrap == {'task_id': 'lt345'}


async def test_delete_with_wait_polls_the_task_of_the_deletion(fake_http_client):
    fake_http_client.on('DELETE', 'api/v1/servers/l2s99?return_task=true', {'task_id': 'lt345'})
    fake_http_client.on('GET', 'api/v1/tasks/lt345', task_response('lt345', TaskState.completed))

    task_wrap = await ServerService(fake_http_client).delete(SERVER_ID, wait=True)

    assert fake_http_client.paths('GET') == ['api/v1/tasks/lt345']
    assert task_wrap is None


async def test_delete_nic_asks_the_publisher_for_the_reference_to_the_task(fake_http_client):
    expected_path = 'api/v1/servers/l2s99/nics/7?return_task=true'
    fake_http_client.on('DELETE', expected_path, {'task_id': 'l2t345'})
    fake_http_client.on('GET', 'api/v1/tasks/l2t345', task_response('l2t345', TaskState.completed))

    task_wrap = await NicService(fake_http_client, SERVER_ID).delete(7, wait=True)

    assert fake_http_client.paths('DELETE') == [expected_path]
    assert fake_http_client.paths('GET') == ['api/v1/tasks/l2t345']
    assert task_wrap is None


async def test_delete_tag_percent_encodes_name_in_path(fake_http_client):
    # Тег — последний сегмент пути (`tags/{**tag}`), publisher декодирует его сам:
    # незакодированный разделитель увёл бы удаление на чужой маршрут.
    expected_path = 'api/v1/servers/l2s99/tags/team%2Fprod'
    fake_http_client.on('DELETE', expected_path, None)

    await ServerService(fake_http_client).tags(SERVER_ID).delete('team/prod')

    assert fake_http_client.requests == [FakeRequest('DELETE', expected_path)]
