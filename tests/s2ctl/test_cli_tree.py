import datetime
import json
import pathlib
import sys
import types
from itertools import chain

import click
import pytest
from click.testing import CliRunner

from s2ctl import context, entrypoint, params
from s2ctl.entrypoint import entry_point
from ssclient.client import SSClient
from tests.s2ctl.conftest import APIKEY

# Состав CLI: группа или команда попадает сюда, только если её модуль импортирован
# в s2ctl/__init__.py — незарегистрированный модуль не виден ни в CLI, ни в бинаре
# (bundle/bundle.py импортирует один s2ctl.entrypoint).
EXPECTED_TOP_LEVEL_COMMANDS = frozenset({
    'affinity-group',
    'ansible',
    'applications',
    'backup-storages',
    'context',
    'domain',
    'gateway',
    'images',
    'install-autocomplete',
    'llm',
    'locations',
    'network',
    'project',
    'server',
    'ssh-key',
    'task',
    'vmware',
})

EXPECTED_PROJECT_COMMANDS = frozenset({
    'consumption',
    'consumption-daily',
    'consumption-resources',
    'show',
})

EXPECTED_AFFINITY_GROUP_COMMANDS = frozenset({
    'create',
    'delete',
    'get',
    'list',
})

EXPECTED_GATEWAY_COMMANDS = frozenset({
    'add-nic',
    'add-tag',
    'create',
    'delete',
    'delete-nic',
    'delete-tag',
    'get',
    'get-firewall',
    'get-nat',
    'list',
    'rename',
    'replace-firewall',
    'replace-nat',
    'restart',
    'set-bandwidth',
    'start',
    'stop',
})

EXPECTED_SERVER_COMMANDS = frozenset({
    'add-nic',
    'add-tag',
    'add-volume',
    'clone',
    'create',
    'create-restore-point',
    'create-snapshot',
    'delete',
    'delete-nic',
    'delete-restore-point',
    'delete-snapshot',
    'delete-tag',
    'delete-volume',
    'disable-backup',
    'edit',
    'edit-nic',
    'edit-volume',
    'enable-backup',
    'get',
    'get-backup',
    'get-nic',
    'get-snapshot',
    'get-volume',
    'list',
    'list-backup-storage',
    'list-nic',
    'list-restore-point',
    'list-snapshot',
    'list-volume',
    'power-off',
    'power-on',
    'price',
    'reboot',
    'rename',
    'reset',
    'restore-backup',
    'restore-backup-nearby',
    'rollback-snapshot',
    'set-backup-schedule',
    'set-configuration',
    'shutdown',
})


EXPECTED_LLM_COMMANDS = frozenset({
    'connect',
    'connection',
    'group',
    'key',
    'model',
    'package',
    'requests',
    'usage',
})

EXPECTED_LLM_SUBGROUP_COMMANDS = types.MappingProxyType({
    'group': frozenset({'create', 'disable', 'get', 'list', 'set-models', 'set-tags'}),
    'key': frozenset({'delete', 'get', 'issue', 'list', 'lock', 'secret', 'set-tags', 'unlock'}),
    'model': frozenset({'get', 'list'}),
    'package': frozenset({'get', 'plans'}),
})

EXPECTED_VMWARE_COMMANDS = frozenset({
    'edge',
    'gpu-models',
    'images',
    'locations',
    'network',
    'server',
})

EXPECTED_VMWARE_NETWORK_COMMANDS = frozenset({
    'connect-servers',
    'create-isolated',
    'create-public',
    'create-routed',
    'delete',
    'get',
    'list',
    'rename',
    'set-bandwidth',
})

EXPECTED_VMWARE_SERVER_COMMANDS = frozenset({
    'add-volume',
    'connect-client-network',
    'connect-shared-network',
    'copy',
    'create',
    'create-snapshot',
    'delete',
    'delete-snapshot',
    'delete-volume',
    'disable-nested-hypervisor',
    'disconnect-nic',
    'edit-nic',
    'edit-volume',
    'enable-nested-hypervisor',
    'get',
    'get-firewall',
    'get-snapshot',
    'get-volume',
    'list',
    'list-nic',
    'list-volume',
    'power-off',
    'power-on',
    'reboot',
    'rebuild',
    'rename',
    'replace-firewall',
    'reset',
    'restore-snapshot',
    'set-computer-name',
    'set-configuration',
    'shutdown',
    'verify',
})

EXPECTED_VMWARE_EDGE_COMMANDS = frozenset({
    'delete-nat-rule',
    'delete-vpn-tunnel',
    'get-firewall',
    'get-nat',
    'get-vpn',
    'replace-firewall',
    'set-bandwidth',
    'upsert-nat-rule',
    'upsert-vpn-tunnel',
})


def test_top_level_commands_registered():
    assert set(entry_point.commands) == EXPECTED_TOP_LEVEL_COMMANDS


def test_server_group_commands_registered():
    assert set(entry_point.commands['server'].commands) == EXPECTED_SERVER_COMMANDS


def test_gateway_group_commands_registered():
    assert set(entry_point.commands['gateway'].commands) == EXPECTED_GATEWAY_COMMANDS


def test_vmware_group_commands_registered():
    assert set(entry_point.commands['vmware'].commands) == EXPECTED_VMWARE_COMMANDS


def test_vmware_network_group_commands_registered():
    vmware_group = entry_point.commands['vmware']

    assert set(vmware_group.commands['network'].commands) == EXPECTED_VMWARE_NETWORK_COMMANDS


def test_vmware_server_group_commands_registered():
    vmware_group = entry_point.commands['vmware']

    assert set(vmware_group.commands['server'].commands) == EXPECTED_VMWARE_SERVER_COMMANDS


def test_vmware_edge_group_commands_registered():
    vmware_group = entry_point.commands['vmware']

    assert set(vmware_group.commands['edge'].commands) == EXPECTED_VMWARE_EDGE_COMMANDS


def test_affinity_group_commands_registered():
    assert set(entry_point.commands['affinity-group'].commands) == EXPECTED_AFFINITY_GROUP_COMMANDS


def test_project_group_commands_registered():
    assert set(entry_point.commands['project'].commands) == EXPECTED_PROJECT_COMMANDS


def test_llm_group_commands_registered():
    assert set(entry_point.commands['llm'].commands) == EXPECTED_LLM_COMMANDS


@pytest.mark.parametrize('subgroup,expected_commands', EXPECTED_LLM_SUBGROUP_COMMANDS.items())
def test_llm_subgroup_commands_registered(subgroup, expected_commands):
    llm_group = entry_point.commands['llm']

    assert set(llm_group.commands[subgroup].commands) == expected_commands


def test_help_lists_every_top_level_command():
    runner = CliRunner()

    result = runner.invoke(entry_point, ('--help',))

    assert result.exit_code == 0
    listed = set(result.output.split())
    assert EXPECTED_TOP_LEVEL_COMMANDS <= listed


# Инварианты состава команд проверяются обходом дерева, а не перечислением: команда,
# заведённая мимо общих декораторов `output_option`/`wait_option`, обязана падать здесь,
# а не обнаруживаться на ревью.

# Ссылка на задачу в ответе publisher'а: у заказа сервера рядом с ней едет id созданной
# машины, у подключения серверов к сети — по задаче на каждый сервер.
_TASK_REFERENCE_FIELDS = frozenset(('task_id', 'task_ids', 'server_id'))

# Значения обязательных параметров, которые заглушке всё равно, но команде — нет:
# составной id разбирается колбэком до запроса.
_ID_BY_PARSER = types.MappingProxyType({
    params.parse_gateway_id: 'l1e2',
    params.parse_network_id: 'l1n2',
    params.parse_network_ids: 'l1n2',
    params.parse_affinity_group_id: 'l1g2',
    params.parse_server_id: 'l1s2',
    params.parse_task_id: 'l2t3',
})

# Значения, которые команда иначе возьмёт не из аргументов: запись DNS требует поля
# своего типа, правило NAT — адрес, который платформа за него не подставляет,
# правка интерфейса — хотя бы одно изменяемое поле,
# а установка автодополнения — оболочку из окружения прогона.
_EXTRA_ARGS = types.MappingProxyType({
    'domain create-record': ('--ip', '10.0.0.1'),
    'domain update-record': ('--ip', '10.0.0.1'),
    'install-autocomplete': ('bash',),
    'server edit-nic': ('--bandwidth', '10'),
    'vmware edge upsert-nat-rule': ('--original-ip', '10.0.0.1'),
})

# Команды, про которые заглушка ничего сказать не может, и почему:
# ответ этих операций — тело самой сущности, а заглушка отвечает ссылкой на задачу
# на любую мутацию, кроме создания тега, поэтому ссылку от сущности здесь не отличить;
# `ansible get-inventory` операции контракта не соответствует вовсе — он собирает
# инвентарь из уже прочитанных серверов, и собирать его заглушке не из чего;
# `llm key secret` печатает тело ответа целиком, и ссылку заглушки он печатает как секрет.
_STUB_BLIND_COMMANDS = frozenset({
    'ansible get-inventory',
    'llm key secret',
    'server price',
    'ssh-key create',
})


class _AnyResponse(dict):
    """Ответ на любой маршрут: на любое поле — сущность под этим именем.

    Множественное имя поля даёт список сущностей, единственное — одну: этого хватает,
    чтобы довести до конца и команду чтения, и команду асинхронной операции.
    """

    def __missing__(self, key):
        entity = _AnyResponse({'id': key, 'name': key})
        if key.endswith('s'):
            return [entity]
        return entity


class _AnyApi(object):
    """Порт HTTP, отвечающий на любой запрос: маршруты проверены на клиентском слое."""

    async def get(self, path):
        # Чтение задачу не заводит: ссылка на неё в ответе чтения сделала бы
        # неотличимой команду, печатающую тело ответа целиком.
        return _AnyResponse({})

    async def post(self, path, payload=None):
        if path.endswith('/tags'):
            return _AnyResponse(payload)
        return _AnyResponse({'task_id': 'l1t9'})

    async def put(self, path, payload=None):
        return _AnyResponse({'task_id': 'l1t9'})

    async def patch(self, path, payload=None):
        return _AnyResponse({'task_id': 'l1t9'})

    async def delete(self, path):
        return _AnyResponse({'task_id': 'l1t9'})


def _commands_of_cli(command=entry_point, path=()):
    """Каждая команда и подгруппа CLI: сам `entry_point` — это CLI, а не команда в нём."""
    if isinstance(command, click.Group):
        for name, subcommand in command.commands.items():
            yield ' '.join(path + (name,)), subcommand
            yield from _commands_of_cli(subcommand, path + (name,))


def _leaf_commands(command=entry_point, path=()):
    if isinstance(command, click.Group):
        for name, subcommand in command.commands.items():
            yield from _leaf_commands(subcommand, path + (name,))
    else:
        yield ' '.join(path), command


# Файл, который команда читает целиком: набор правил — массивом, расписание бэкапа — объектом.
_FILE_BY_PARSER = types.MappingProxyType({
    params.parse_rules: ('rules.json', '[]'),
    params.parse_backup_schedule: ('schedule.json', '{"hour": 1, "minute": 0}'),
})


# Дата обязательного параметра-даты: строку команда разбирает форматом самого параметра.
_DATE_OF_ANY_FORMAT = datetime.date(2026, 1, 1)


def _argument_value(param, files_dir: pathlib.Path) -> str:
    if param.callback in _ID_BY_PARSER:
        return _ID_BY_PARSER[param.callback]
    if isinstance(param.type, click.Choice):
        return param.type.choices[0]
    if isinstance(param.type, click.File):
        return str(files_dir / _FILE_BY_PARSER[param.callback][0])
    if isinstance(param.type, click.DateTime):
        return _DATE_OF_ANY_FORMAT.strftime(param.type.formats[0])
    return '1'


def _required_args(command, files_dir: pathlib.Path):
    options, arguments = [], []
    for param in command.params:
        if not param.required:
            continue
        if isinstance(param, click.Argument):
            arguments.append(_argument_value(param, files_dir))
        elif getattr(param, 'is_bool_flag', False) or param.is_flag:
            options.append(param.opts[0])
        else:
            options.extend([param.opts[0], _argument_value(param, files_dir)])
    return tuple(options + arguments)


def _prints_task_reference(output: str) -> bool:
    try:
        printed = json.loads(output)
    except ValueError:
        return False
    if not isinstance(printed, dict):
        return False
    return bool(printed) and set(printed) <= _TASK_REFERENCE_FIELDS


class _EmptyContextManager(object):
    """Контексты без keyring: ключа проекта достать нечем, и открывать файл нечего.

    Открытие настоящего keyring — argon2 на каждый вызов CLI, и обход всего дерева
    команд с ним идёт минуты. Ключа в конфигурации прогона всё равно нет, поэтому
    подмена ничего не скрывает: команда, которой ключ нужен, отказывает и здесь.
    """

    def __init__(self, config_manager, keyring_key: str, keyring_path: str) -> None:
        self.config_manager = config_manager

    def get_current_apikey(self) -> None:
        raise RuntimeError("context doesn't exist")


@pytest.fixture
def without_api_key(cli_config, monkeypatch):
    monkeypatch.setattr(entrypoint, 'ContextManager', _EmptyContextManager)


class _MemoryKeyring(object):
    """Keyring контекстов без argon2.

    Ключ шифрования настоящего `CryptFileKeyring` разворачивается argon2 в конструкторе
    `ContextManager`, а тот создаётся на каждый вызов CLI: обход всего дерева команд
    стоил бы полутора минут на одном тесте. Ключи проектов при этом остаются
    настоящими — хранятся в памяти на один вызов.
    """

    file_path = ''
    keyring_key = ''

    def __init__(self) -> None:
        self._passwords = {}

    def set_password(self, service: str, name: str, password: str) -> None:
        self._passwords[(service, name)] = password

    def get_password(self, service: str, name: str):
        return self._passwords.get((service, name))

    def delete_password(self, service: str, name: str) -> None:
        self._passwords.pop((service, name), None)


@pytest.fixture
def stub_api(cli_config, monkeypatch, tmp_path):
    """Сервис команда берёт фабрикой клиента — подменяется она во всех модулях команд."""
    monkeypatch.setattr(context, 'CryptFileKeyring', _MemoryKeyring)
    for module_name, module in tuple(sys.modules.items()):
        if module_name.startswith('s2ctl.cmd_') and hasattr(module, 'client_factory'):
            monkeypatch.setattr(module, 'client_factory', lambda _ctx: SSClient(_AnyApi()))

    # Ключ IPsec команда спрашивает интерактивно, если он не пришёл переменной окружения.
    monkeypatch.setenv('S2CTL_VPN_SHARED_KEY', 'secret')

    for file_name, file_content in _FILE_BY_PARSER.values():
        (tmp_path / file_name).write_text(file_content)
    return tmp_path


def test_every_command_prints_through_the_shared_output_option():
    without_output = [
        name
        for name, command in _leaf_commands()
        if 'output' not in {param.name for param in command.params}
    ]

    # Печатать в машинном формате умеет любая команда: разбирать вывод CLI приходится
    # и скриптам пользователя, и следующей команде в конвейере.
    assert without_output == []


def test_help_of_every_command_needs_no_api_key(without_api_key):
    """Справка доступна без ключа проекта — на любой глубине дерева команд.

    Ключ нужен в момент вызова команды, а не разбора её группы: клиент API,
    созданный колбэком группы, делал бы `--help` подкоманды недоступным, потому
    что click выполняет группу до того, как доберётся до самого `--help`.
    """
    refused = {}
    for name, _command in _commands_of_cli():
        invocation = CliRunner().invoke(entry_point, tuple(name.split()) + ('--help',))
        if invocation.exit_code != 0:
            refused[name] = invocation.output

    assert refused == {}


def test_every_command_offers_a_description():
    without_description = [name for name, command in _commands_of_cli() if not command.help]

    # Описание команды — то, что видно в списке команд группы: без него `--help` группы
    # перечисляет имена, по которым выбрать команду можно только угадав.
    assert without_description == []


def test_every_option_offers_help():
    # Обход дерева команд начинается с самого `entry_point`: его глобальные опции
    # ни в одну команду не входят, а в справке печатаются наравне с ними.
    without_help = [
        '{name} {option}'.format(name=name, option=param.opts[0])
        for name, command in chain((('s2ctl', entry_point),), _commands_of_cli())
        for param in command.params
        if isinstance(param, click.Option) and not param.hidden and not param.help
    ]

    # Текст подсказки не проверяется — проверяется, что он есть: опция без help
    # печатается в справке одним своим именем, и назначение её пользователь узнаёт
    # только из отказа команды. Скрытая опция в справке не печатается вовсе.
    assert without_help == []


def test_asynchronous_command_is_exactly_the_one_that_offers_wait(stub_api):
    mismatched = {}
    for name, command in _leaf_commands():
        if name in _STUB_BLIND_COMMANDS:
            continue
        argv = tuple(name.split()) + _required_args(command, stub_api)
        argv += _EXTRA_ARGS.get(name, ()) + ('--output', 'json')
        invocation = CliRunner().invoke(entry_point, ('-k', APIKEY) + argv)

        assert invocation.exit_code == 0, '{name}: {output}'.format(
            name=name, output=invocation.output,
        )
        offers_wait = 'wait' in {param.name for param in command.params}
        if _prints_task_reference(invocation.output) != offers_wait:
            mismatched[name] = offers_wait

    # Ссылку на задачу команда отдаёт без `--wait` — это критерий приёмки: id задачи
    # доступен скрипту сразу. И обратно: напечатав ссылку на задачу, команда обязана
    # уметь её дождаться — иначе `--wait` у неё просто забыли.
    assert mismatched == {}
