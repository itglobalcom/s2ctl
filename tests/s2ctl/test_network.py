import pytest
from click.testing import CliRunner

from s2ctl.entrypoint import entry_point
from ssclient.network.network_id import NETWORK_ID_TEMPLATE
from tests.conftest import FakeRequest
from tests.s2ctl.conftest import APIKEY

_USAGE_ERROR_EXIT_CODE = 2

PUBLIC_NETWORKS_PATH = 'api/v1/networks/public'
PUBLIC_NETWORK_PATH = '{path}/l1n5'.format(path=PUBLIC_NETWORKS_PATH)
TASK_REFERENCE = {'task_id': 'l1t9'}


def _invoke(*args):
    return CliRunner().invoke(entry_point, ('-k', APIKEY, 'network') + args)


def test_malformed_network_id_is_reported_as_bad_parameter(cli_config):
    result = _invoke('get', 'n1l3')

    assert result.exit_code == _USAGE_ERROR_EXIT_CODE
    # Мусорный id отсекает доменный тип на границе click — до запроса к API.
    assert NETWORK_ID_TEMPLATE in result.output
    assert result.exc_info[0] is SystemExit


# Команды `public-*` бьют в маршруты публичных сетей проекта, а не изолированных;
# необязательные опции `public-create` на провод уходят только заданными.
_PUBLIC_COMMAND_CASES = (
    (('public-list',), FakeRequest('GET', PUBLIC_NETWORKS_PATH), {'public_networks': []}),
    (('public-get', 'l1n5'), FakeRequest('GET', PUBLIC_NETWORK_PATH), {'public_network': {'id': 'l1n5'}}),
    (
        ('public-create', '--location', 'l1', '--prefix-length', '29', '--name', 'web'),
        FakeRequest('POST', PUBLIC_NETWORKS_PATH, {'location_id': 'l1', 'prefix_length': 29, 'name': 'web'}),
        TASK_REFERENCE,
    ),
    (
        (
            'public-create', '--location', 'l1', '--prefix-length', '29', '--name', 'web',
            '--cluster-type-id', '2', '--description', 'frontends',
        ),
        FakeRequest('POST', PUBLIC_NETWORKS_PATH, {
            'location_id': 'l1',
            'prefix_length': 29,
            'name': 'web',
            'cluster_type_id': 2,
            'description': 'frontends',
        }),
        TASK_REFERENCE,
    ),
    (
        ('public-delete', 'l1n5'),
        FakeRequest('DELETE', '{path}?return_task=true'.format(path=PUBLIC_NETWORK_PATH)),
        TASK_REFERENCE,
    ),
    (
        ('public-add-tag', 'l1n5', '--name', 'prod'),
        FakeRequest('POST', '{path}/tags'.format(path=PUBLIC_NETWORK_PATH), {'value': 'prod'}),
        {'value': 'prod'},
    ),
    (
        ('public-delete-tag', 'l1n5', '--name', 'prod'),
        FakeRequest('DELETE', '{path}/tags/prod'.format(path=PUBLIC_NETWORK_PATH)),
        None,
    ),
)


@pytest.mark.parametrize('command_args,expected_request,response', _PUBLIC_COMMAND_CASES)
def test_public_command_reaches_its_operation_of_the_contract(
    cli_http_client, command_args, expected_request, response,
):
    cli_http_client.on(expected_request.method, expected_request.path, response)

    result = _invoke(*command_args)

    assert result.exit_code == 0, result.output
    assert cli_http_client.requests == [expected_request]


@pytest.mark.parametrize('command_args', (
    ('public-get', 'n1l5'),
    ('public-delete', 'n1l5'),
    ('public-add-tag', 'n1l5', '--name', 'prod'),
))
def test_public_command_refuses_malformed_network_id(cli_http_client, command_args):
    result = _invoke(*command_args)

    assert result.exit_code == _USAGE_ERROR_EXIT_CODE
    assert NETWORK_ID_TEMPLATE in result.output
    assert cli_http_client.requests == []
