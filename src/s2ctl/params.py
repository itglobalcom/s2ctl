import datetime
import json
from typing import IO, Any, List, Optional, Sequence, Tuple, TypeVar, cast

import click

from ssclient.affinity_group_id import AFFINITY_GROUP_ID_TEMPLATE, AffinityGroupId
from ssclient.gateway.gateway_id import GATEWAY_ID_TEMPLATE, GatewayId
from ssclient.network.network_id import NETWORK_ID_TEMPLATE, NetworkId
from ssclient.server.backup_entities import BackupScheduleEntity, Weekday
from ssclient.server.nic import ProjectNicCreationData, PublicNicCreationData
from ssclient.server.server_id import SERVER_ID_TEMPLATE, ServerId
from ssclient.task_id import TaskId, supported_formats_hint

RULES_FILE_HELP = (
    'Path to the file with the whole rule set in JSON, as printed by the matching '
    + '"get-*" command with "--output json" — either the array of rules itself or the '
    + 'object carrying it in "rules". Pass "-" to read the set from stdin. '
    + 'For "vmware edge replace-firewall" the round trip is lossy: the request of the API '
    + 'has no per-rule "enabled" and "description", so these two fields of a rule printed '
    + 'by "get-firewall" are dropped. '
    + 'For "gateway replace-firewall" and "gateway replace-nat" a field left out of a rule '
    + 'does not mean "keep it as it is": the API refuses the whole set with "400", naming '
    + 'the missing "action", "direction", "protocol" or "type" and the index of the rule '
    + 'it belongs to, so every field of every rule belongs in the file. A platform older '
    + 'than that check reads a missing field as the first value of its dictionary — '
    + '"Allow", "In", "ICMP" and "SNAT" — and applies such a rule without a word.'
)

SCHEDULE_FILE_HELP = (
    'Path to the file with the whole backup schedule in JSON: "hour" and "minute" of the copy '
    + 'and the "daily", "weekly" and "monthly" rules, a rule left out is off; "weekday" of the '
    + 'weekly rule is a day name from "monday" to "sunday". The file may be '
    + 'the output of "server get-backup --output json" as it is, the schedule is taken out of '
    + 'its "schedule". Pass "-" to read the schedule from stdin. The storages and the limits of '
    + 'the rules are printed by "server list-backup-storage" and "backup-storages".'
)

_NETWORK_ID_HINT = 'network id format: {template}'.format(template=NETWORK_ID_TEMPLATE)
_GATEWAY_ID_HINT = 'gateway id format: {template}'.format(template=GATEWAY_ID_TEMPLATE)
_GROUP_ID_HINT = 'affinity group id format: {template}'.format(
    template=AFFINITY_GROUP_ID_TEMPLATE,
)
_SERVER_ID_HINT = 'server id format: {template}'.format(template=SERVER_ID_TEMPLATE)
_TASK_ID_HINT = 'supported task id formats: {hint}'.format(hint=supported_formats_hint())
_PUBLIC_NIC_HINT = 'public network interface format: BANDWIDTH[:IP_COUNT], e.g. "100" or "100:3"'
_PROJECT_NIC_HINT = (
    'project network interface format: NETWORK_ID[:IP[,IP...]], e.g. "l1n5" or "l1n5:10.0.0.5,", '
    + 'where NETWORK_ID is {template}'
).format(template=NETWORK_ID_TEMPLATE)
_NIC_PART_SEPARATOR = ':'
_IP_SEPARATOR = ','
_RULES_FIELD = 'rules'
_SCHEDULE_FIELD = 'schedule'
_BACKUP_STATE_FIELD = 'enabled'
_WEEKLY_FIELD = 'weekly'
_WEEKDAY_FIELD = 'weekday'
_WEEKDAYS = tuple(weekday.value for weekday in Weekday)

_PERIOD_DATE = click.DateTime(formats=('%Y-%m-%d',))
_PERIOD_FROM_HELP = (
    'First day of the period, YYYY-MM-DD in the time zone of the partner, inclusive. '
    + 'Defaults to the first day of the current month.'
)
_PERIOD_TO_HELP = (
    'Last day of the period, YYYY-MM-DD in the time zone of the partner, inclusive. '
    + 'Defaults to today.'
)

_ParsedId = TypeVar('_ParsedId')


def parse_network_id(_ctx, _click_param, raw_id: Optional[str]) -> Optional[NetworkId]:
    if raw_id is None:
        return None
    return _parsed(NetworkId.try_parse(raw_id), _NETWORK_ID_HINT)


def parse_network_ids(_ctx, _click_param, raw_ids: Sequence[str]) -> Tuple[NetworkId, ...]:
    return tuple(
        _parsed(NetworkId.try_parse(raw_id), _NETWORK_ID_HINT) for raw_id in raw_ids
    )


def parse_ip_addresses(_ctx, _click_param, raw_addresses: Sequence[str]) -> Tuple[Optional[str], ...]:
    return tuple(_platform_assigned_as_none(raw_address) for raw_address in raw_addresses)


def parse_public_nics(
    _ctx, _click_param, raw_nics: Sequence[str],
) -> Tuple[PublicNicCreationData, ...]:
    return tuple(_public_nic(raw_nic) for raw_nic in raw_nics)


def parse_project_nics(
    _ctx, _click_param, raw_nics: Sequence[str],
) -> Tuple[ProjectNicCreationData, ...]:
    return tuple(_project_nic(raw_nic) for raw_nic in raw_nics)


def parse_gateway_id(_ctx, _click_param, raw_id: str) -> GatewayId:
    return _parsed(GatewayId.try_parse(raw_id), _GATEWAY_ID_HINT)


def parse_affinity_group_id(_ctx, _click_param, raw_id: str) -> AffinityGroupId:
    return _parsed(AffinityGroupId.try_parse(raw_id), _GROUP_ID_HINT)


def parse_server_id(_ctx, _click_param, raw_id: str) -> ServerId:
    return _parsed(ServerId.try_parse(raw_id), _SERVER_ID_HINT)


def parse_task_id(_ctx, _click_param, raw_id: str) -> TaskId:
    return _parsed(TaskId.try_parse(raw_id), _TASK_ID_HINT)


def parse_rules(_ctx, _click_param, rules_file: IO) -> List[Any]:
    raw_rules = rules_file.read()
    if not raw_rules.strip():
        # Пустой файл и есть пустой набор: под `--output table` парная `get-*`
        # печатает набор без правил пустым выводом.
        return []

    try:
        rules = json.loads(raw_rules)
    except ValueError as exc:
        raise click.BadParameter('file content is not valid JSON') from exc

    if isinstance(rules, dict):
        # `vmware edge get-firewall` печатает набор правил внутри объекта, вместе
        # с состоянием самого экрана: round-trip принимает и такой файл.
        rules = rules.get(_RULES_FIELD)
    if not isinstance(rules, list):
        raise click.BadParameter('file must contain a JSON array of rules')
    return rules


def rules_file_option(func):
    return click.option(
        '--rules-file',
        'rules',
        type=click.File('r'),
        required=True,
        callback=parse_rules,
        help=RULES_FILE_HELP,
    )(func)


def parse_backup_schedule(
    _ctx, _click_param, schedule_file: Optional[IO],
) -> Optional[BackupScheduleEntity]:
    if schedule_file is None:
        return None
    try:
        schedule = json.loads(schedule_file.read())
    except ValueError as exc:
        raise click.BadParameter('file content is not valid JSON') from exc

    if isinstance(schedule, dict) and _BACKUP_STATE_FIELD in schedule:
        schedule = schedule.get(_SCHEDULE_FIELD)
    if not isinstance(schedule, dict):
        raise click.BadParameter('file must contain a JSON object of the backup schedule')
    weekly = schedule.get(_WEEKLY_FIELD)
    if isinstance(weekly, dict) and weekly.get(_WEEKDAY_FIELD) not in _WEEKDAYS:
        raise click.BadParameter('"weekday" of the weekly rule must be one of: {days}'.format(
            days=', '.join(_WEEKDAYS),
        ))
    return cast(BackupScheduleEntity, schedule)


def schedule_file_option(flag: str, dest: str, *, required: bool):
    return click.option(
        flag,
        dest,
        type=click.File('r'),
        required=required,
        callback=parse_backup_schedule,
        help=SCHEDULE_FILE_HELP,
    )


def parse_date(_ctx, _click_param, day: Optional[datetime.datetime]) -> Optional[datetime.date]:
    if day is None:
        return None
    return day.date()


def period_options(func):
    period_to = click.option(
        '--to', 'period_to', type=_PERIOD_DATE, callback=parse_date, help=_PERIOD_TO_HELP,
    )
    period_from = click.option(
        '--from', 'period_from', type=_PERIOD_DATE, callback=parse_date, help=_PERIOD_FROM_HELP,
    )
    return period_from(period_to(func))


def _public_nic(raw_nic: str) -> PublicNicCreationData:
    raw_bandwidth, separator, raw_count = raw_nic.partition(_NIC_PART_SEPARATOR)
    bandwidth = _nic_number(raw_bandwidth)
    if not separator:
        return PublicNicCreationData(bandwidth_mbps=bandwidth)
    return PublicNicCreationData(bandwidth_mbps=bandwidth, ip_address_count=_nic_number(raw_count))


def _nic_number(raw_number: str) -> int:
    try:
        return int(raw_number)
    except ValueError as exc:
        raise click.BadParameter(_PUBLIC_NIC_HINT) from exc


def _project_nic(raw_nic: str) -> ProjectNicCreationData:
    raw_network_id, separator, raw_addresses = raw_nic.partition(_NIC_PART_SEPARATOR)
    network_id = _parsed(NetworkId.try_parse(raw_network_id), _PROJECT_NIC_HINT)
    if not separator:
        return ProjectNicCreationData(network_id=network_id)
    return ProjectNicCreationData(
        network_id=network_id,
        ip_addresses=tuple(
            _platform_assigned_as_none(raw_address.strip())
            for raw_address in raw_addresses.split(_IP_SEPARATOR)
        ),
    )


def _platform_assigned_as_none(raw_address: str) -> Optional[str]:
    return raw_address or None


def _parsed(parsed_id: Optional[_ParsedId], hint: str) -> _ParsedId:
    """Разбор составного id падает до запроса: пользователь видит формат, а не отказ API."""
    if parsed_id is None:
        raise click.BadParameter(hint)
    return parsed_id
