import asyncio
import string
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import click
from click.core import Context

from s2ctl.click import S2CTLCommand, echo, output_option, wait_option
from s2ctl.client import client_factory
from s2ctl.entrypoint import entry_point
from s2ctl.formatters import general_fields_sort
from s2ctl.params import (
    parse_ip_addresses,
    parse_network_id,
    parse_project_nics,
    parse_public_nics,
    parse_server_id,
    schedule_file_option,
)
from ssclient.network.network_id import NetworkId
from ssclient.server.backup_entities import BackupScheduleEntity
from ssclient.server.nic import ProjectNicCreationData, PublicNicCreationData
from ssclient.server.server import ServerApplication, ServerService, VolumeCreationData
from ssclient.server.server_id import SERVER_ID_TEMPLATE, ServerId

SERVER_ID_ARG = 'server-id'

_SCHEDULE_FILE_FLAG = '--schedule-file'
_SCHEDULE_DEST = 'schedule'
_IP_HELP = (
    'IP address of the interface in the project network. May be multiple, up to "max_ipv4_per_nic" '
    + 'of the location (see "locations" command). Pass an empty value ("") to let the platform '
    + 'assign the address at that position.'
)
_IP_COUNT_HELP = (
    'Number of IP addresses of the interface in the shared public network, up to "max_ipv4_per_nic" '
    + 'of the location (see "locations" command).'
)
_RESTORE_POINT_ID_HELP = 'Restore point identifier (see "list-restore-point").'
_APPLICATION_PARAMETER_HINT = (
    'application parameter format: APPLICATION:NAME=VALUE, e.g. "wordpress:admin_email=me@example.com"'
)

ApplicationParameter = Tuple[str, str, str]

_GROUP_HELP = (
    'Manage virtual servers inside your project.'
    + '\n\n'
    + 'Commands take the server id in the {template} format, as printed by "list".'
).format(template=SERVER_ID_TEMPLATE)

_SERVER_FIELDS_ORDER = (
    'id',
    'name',
    'state',
    'created',
    'is_power_on',
    'image_id',
    'location_id',
    'cpu',
    'ram_mb',
    'volumes',
    'nics',
    'login',
    'password',
    'ssh_key_ids',
)


class VolumeType(click.types.ParamType[VolumeCreationData]):
    name = '<(NAME:)SIZE{M|G}>'

    def convert(self, value: Any, param, ctx) -> VolumeCreationData:  # noqa: WPS110
        splitted_value = value.rsplit(':', 1)
        if len(splitted_value) == 1:
            name = 'boot'
            size = splitted_value[0]
        elif len(splitted_value) == 2:
            name = str(splitted_value[0])
            size = splitted_value[1]
        else:
            self.fail('it would appear that format of value is wrong', param, ctx)

        size = SizeType().convert(size, param, ctx)
        return VolumeCreationData(name, size)


class SizeType(click.types.ParamType[int]):
    name = '<INT{M|G}>'

    def convert(self, value: Any, param, ctx) -> int:  # noqa: WPS110
        if value:
            suffix = value[-1].lower()
        else:
            suffix = ''

        if suffix in string.digits:
            suffix = 'm'
            size = int(value)
        elif suffix in {'m', 'g'}:
            size = int(value[:-1])
        else:
            self.fail(
                '{suffix} wrong size suffix (available only m, g)'.format(suffix=suffix), param, ctx,
            )

        if suffix == 'g':
            size *= 1024
        return size


def _parse_application_parameters(
    _ctx, _click_param, raw_parameters: Sequence[str],
) -> Tuple[ApplicationParameter, ...]:
    return tuple(_parse_application_parameter(raw_parameter) for raw_parameter in raw_parameters)


def _parse_application_parameter(raw_parameter: str) -> ApplicationParameter:
    application_id, _, assignment = raw_parameter.partition(':')
    name, separator, parameter_value = assignment.partition('=')
    if not application_id or not name or not separator:
        raise click.BadParameter(_APPLICATION_PARAMETER_HINT)
    return application_id, name, parameter_value


def _server_applications(
    application_ids: Sequence[str],
    application_parameters: Sequence[ApplicationParameter],
    llm_key_applications: Sequence[str],
) -> Tuple[ServerApplication, ...]:
    """Приложения заказа: параметры и выдача ключа LLM — только у приложений из `--application`."""
    ordered_ids = tuple(dict.fromkeys(application_ids))
    if len(ordered_ids) != len(application_ids):
        raise click.UsageError('--application names the same application more than once')
    _check_ordered(ordered_ids, {parameter[0] for parameter in application_parameters} | set(llm_key_applications))
    return tuple(
        ServerApplication(
            application_id=application_id,
            parameter_values={
                name: parameter_value
                for owner_id, name, parameter_value in application_parameters
                if owner_id == application_id
            },
            issue_llm_key=application_id in llm_key_applications,
        )
        for application_id in ordered_ids
    )


def _check_ordered(ordered_ids: Sequence[str], referenced_ids: Set[str]) -> None:
    not_ordered = sorted(referenced_ids - set(ordered_ids))
    if not_ordered:
        raise click.UsageError(
            'applications not given by --application: {names}'.format(names=', '.join(not_ordered)),
        )


def _get_server_serivce(ctx: Context) -> ServerService:
    return client_factory(ctx).servers()


def sort_server_resp(resp: Dict[str, Any]) -> Dict[str, Any]:
    return general_fields_sort(resp, fields_order=_SERVER_FIELDS_ORDER)


@entry_point.group(help=_GROUP_HELP)
def server():
    """Manage virtual servers inside your project."""


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.option('--name', required=True, help='Name of new server.')
@click.option('--location', required=True, help='Where to create a server (see "locations" command).')
@click.option('--image', required=True, help='OS images which you want to use for new server.')
@click.option('--cpu', required=True, help='CPU cores count.')
@click.option('--ram', type=SizeType(), required=True, help='RAM size (e.g. 1024, 1024M or 1G for 1Gb of RAM).')
@click.option(
    '--volume',
    'volumes',
    type=VolumeType(),
    required=True,
    multiple=True,
    help='Volume size in form VolumeName:VolumeSize. May be multiple. The first specified volume becomes '
    + 'system (boot) and its name is ignored. Therefore it can be skipped. E.g. "--volume 10240 --volume '
    + 'Second:30G" will create a server with 10Gb system (boot) volume and 30Gb volume named "Second". '
    + 'The allowed sizes depend on the location: see "system_volume_min", "windows_system_volume_min", '
    + '"additional_volume_min" and "volume_max" of the "locations" command.',
)
@click.option(
    '--public-network',
    'public_networks',
    multiple=True,
    callback=parse_public_nics,
    help='Interface in the shared public network in the form BANDWIDTH[:IP_COUNT]: bandwidth in Mbps '
    + 'and, optionally, the number of its IP addresses, up to "max_ipv4_per_nic" of the location. '
    + 'May be multiple to create several interfaces. These interfaces go before the ones of '
    + '--project-network.',
)
@click.option(
    '--project-network',
    'project_networks',
    multiple=True,
    callback=parse_project_nics,
    help='Interface in an isolated or public network of the project in the form '
    + 'NETWORK_ID[:IP[,IP...]] (see "network list" and "network public-list"). Without addresses '
    + 'the platform assigns one; an empty position of the list ("l1n5:10.0.0.5,") lets the platform '
    + 'assign that address. May be multiple, the same network included.',
)
@click.option(
    '--ssh-key',
    'ssh_key_ids',
    type=int,
    required=False,
    multiple=True,
    help='Identifier of a SSH key which you want to use to access a server (see "ssh-key" command). May be multiple.',
)
@schedule_file_option('--backup-schedule-file', 'backup', required=False)
@click.option(
    '--application',
    'application_ids',
    multiple=True,
    help='Application to install on the server, by its id as printed by "applications". May be multiple.',
)
@click.option(
    '--application-parameter',
    'application_parameters',
    multiple=True,
    callback=_parse_application_parameters,
    help='Value of a parameter of an application given by --application, in the form '
    + 'APPLICATION:NAME=VALUE. May be multiple. The parameters of an application and whether '
    + 'each of them is required are printed by "applications".',
)
@click.option(
    '--application-llm-key',
    'llm_key_applications',
    multiple=True,
    help='Application given by --application to issue a platform LLM key to; allowed for an '
    + 'application with "llm_key_enabled" in "applications". May be multiple.',
)
@click.pass_context
def create(
    ctx,
    name: str,
    location: str,
    image: str,
    cpu: int,
    ram: int,
    volumes: Sequence[VolumeCreationData],
    public_networks: Sequence[PublicNicCreationData],
    project_networks: Sequence[ProjectNicCreationData],
    ssh_key_ids: List[int],
    backup: Optional[BackupScheduleEntity],
    application_ids: Sequence[str],
    application_parameters: Sequence[ApplicationParameter],
    llm_key_applications: Sequence[str],
    wait: bool,
):
    """Create new virtual server, with the backup service enabled when a backup schedule is given."""
    applications = _server_applications(application_ids, application_parameters, llm_key_applications)
    server_service = _get_server_serivce(ctx)
    service_resp = asyncio.run(
        server_service.create(
            name=name,
            location_id=location,
            image_id=image,
            cpu=cpu,
            ram_mb=ram,
            volumes=volumes,
            networks=(*public_networks, *project_networks),
            ssh_key_ids=ssh_key_ids,
            backup=backup,
            applications=applications,
            wait=wait,
        ),
    )
    echo(service_resp, sorter=sort_server_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--cpu', help='CPU cores count.')
@click.option(
    '--ram',
    type=SizeType(),
    help='RAM size (e.g. 1024, 1024M or 1G for 1Gb of RAM).',
)
@click.pass_context
def edit(ctx, server_id: ServerId, cpu: Optional[int], ram: Optional[int], wait: bool):
    """Change only the specified parameters of a server configuration."""
    server_service = _get_server_serivce(ctx)
    service_resp = asyncio.run(
        server_service.update(server_id=server_id, cpu=cpu, ram_mb=ram, wait=wait),
    )
    echo(service_resp)


@server.command('set-configuration', cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--cpu', type=int, required=True, help='CPU cores count.')
@click.option(
    '--ram',
    type=SizeType(),
    required=True,
    help='RAM size (e.g. 1024, 1024M or 1G for 1Gb of RAM).',
)
@click.pass_context
def set_configuration(ctx, server_id: ServerId, cpu: int, ram: int, wait: bool):
    """Set the whole server configuration: both CPU cores count and RAM size."""
    server_service = _get_server_serivce(ctx)
    service_resp = asyncio.run(
        server_service.set_configuration(server_id=server_id, cpu=cpu, ram_mb=ram, wait=wait),
    )
    echo(service_resp, sorter=sort_server_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--name', required=True, help='New name of the server.')
@click.pass_context
def rename(ctx, server_id: ServerId, name: str, wait: bool):
    """Change the name of a server."""
    server_service = _get_server_serivce(ctx)
    service_resp = asyncio.run(
        server_service.rename(server_id=server_id, name=name, wait=wait),
    )
    echo(service_resp, sorter=sort_server_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option(
    '--name',
    required=True,
    help='Name of the clone; for a clone of a Windows server, no longer than 15 characters.',
)
@click.pass_context
def clone(ctx, server_id: ServerId, name: str, wait: bool):
    """Create a new server, a clone of a stopped server, in the same project and location.

    Do not stop a clone of a Windows server until its OS has applied the new settings
    at the first start: otherwise the clone keeps the addresses and host name of the source.
    """
    server_service = _get_server_serivce(ctx)
    service_resp = asyncio.run(
        server_service.clone(server_id=server_id, name=name, wait=wait),
    )
    echo(service_resp, sorter=sort_server_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.option('--location', required=True, help='Where the server is priced (see "locations" command).')
@click.option('--image', required=True, help='OS image which you want to use for the server.')
@click.option('--cpu', type=int, required=True, help='CPU cores count.')
@click.option('--ram', type=SizeType(), required=True, help='RAM size (e.g. 1024, 1024M or 1G for 1Gb of RAM).')
@click.option(
    '--volume',
    'volumes',
    type=SizeType(),
    required=True,
    multiple=True,
    help='Volume size (e.g. 10240, 1024M or 10G for 10Gb volume). May be multiple. '
    + 'The first specified volume becomes system (boot). The allowed sizes depend on the location: '
    + 'see "system_volume_min", "additional_volume_min" and "volume_max" of the "locations" command.',
)
@click.option(
    '--public-network',
    'public_networks',
    type=int,
    multiple=True,
    help='Bandwidth of the public network interface in Mbps. May be multiple. '
    + 'If omitted, one interface with the minimal bandwidth of the location is priced.',
)
@click.pass_context
def price(
    ctx,
    location: str,
    image: str,
    cpu: int,
    ram: int,
    volumes: Sequence[int],
    public_networks: Sequence[int],
):
    """Get the monthly price of a server configuration."""
    price_service = _get_server_serivce(ctx).prices()
    service_resp = asyncio.run(
        price_service.calculate(
            location_id=location,
            image_id=image,
            cpu=cpu,
            ram_mb=ram,
            volumes=volumes,
            networks=public_networks,
        ),
    )
    echo(service_resp)


@server.command('list', cls=S2CTLCommand)
@output_option
@click.pass_context
def servers_list(ctx):
    """Display all virtual servers in the project."""
    server_service = _get_server_serivce(ctx)
    service_resp = asyncio.run(server_service.list())
    echo(service_resp, sorter=sort_server_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def get(ctx, server_id: ServerId):
    """Get information about a server."""
    server_service = _get_server_serivce(ctx)
    service_resp = asyncio.run(server_service.get(server_id=server_id))
    echo(service_resp, sorter=sort_server_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def delete(ctx, server_id: ServerId, wait: bool):
    """Delete a server."""
    server_service = _get_server_serivce(ctx)
    service_resp = asyncio.run(server_service.delete(server_id=server_id, wait=wait))
    echo(service_resp, sorter=sort_server_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--volume-name', required=True, help='Name of new volume.')
@click.option(
    '--volume-size',
    type=SizeType(),
    required=True,
    help='Size of new volume (e.g. 10240, 1024M or 10G for 10Gb volume). The allowed sizes depend on the '
    + 'location of the server: see "additional_volume_min" and "volume_max" of the "locations" command.',
)
@click.pass_context
def add_volume(ctx, server_id: ServerId, volume_name: str, volume_size: int, wait: bool):
    """Add new storage volume to a server."""
    server_service = _get_server_serivce(ctx)
    volume_service = server_service.volumes(server_id=server_id)
    service_resp = asyncio.run(
        volume_service.create(name=volume_name, size_mb=volume_size, wait=wait),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--volume-id', type=int, required=True, help='Volume identifier.')
@click.option(
    '--volume-size',
    type=SizeType(),
    required=True,
    help='New size of the volume (e.g. 20480, 20480M or 20G for 20Gb volume). '
    + 'Must be greater than current.',
)
@click.option(
    '--volume-name',
    help='New name of the volume. Omitted, the name is kept.',
)
@click.pass_context
def edit_volume(
    ctx, server_id: ServerId, volume_id: int, volume_size: int, volume_name: Optional[str], wait: bool,
):
    """Change the size and the name of a storage volume."""
    server_service = _get_server_serivce(ctx)
    volume_service = server_service.volumes(server_id=server_id)
    service_resp = asyncio.run(
        volume_service.update(
            volume_id=volume_id, size_mb=volume_size, name=volume_name, wait=wait,
        ),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--volume-id', type=int, required=True, help='Volume identifier.')
@click.pass_context
def get_volume(ctx, server_id: ServerId, volume_id: int):
    """Get information about a storage volume."""
    server_service = _get_server_serivce(ctx)
    volume_service = server_service.volumes(server_id=server_id)
    service_resp = asyncio.run(
        volume_service.get(volume_id=volume_id),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def list_volume(ctx, server_id: ServerId):
    """Display all storage volumes of a server."""
    server_service = _get_server_serivce(ctx)
    volume_service = server_service.volumes(server_id=server_id)
    service_resp = asyncio.run(volume_service.list())
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--volume-id', type=int, required=True, help='Volume identifier.')
@click.pass_context
def delete_volume(ctx, server_id: ServerId, volume_id: int, wait: bool):
    """Remove a storage volume from a server."""
    server_service = _get_server_serivce(ctx)
    volume_service = server_service.volumes(server_id=server_id)
    service_resp = asyncio.run(
        volume_service.delete(volume_id=volume_id, wait=wait),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option(
    '--network-id',
    type=str,
    required=False,
    callback=parse_network_id,
    help='Identifier of an isolated or public network of the project '
    + '(see "network list" and "network public-list").',
)
@click.option('--ip', 'ip_addresses', multiple=True, callback=parse_ip_addresses, help=_IP_HELP)
@click.option(
    '--bandwidth',
    type=int,
    required=False,
    help='Public network interface bandwidth. '
    + 'Interface bandwidth in Mbps, the bandwidth value must be a multiple of 10 Mbps.',
)
@click.option('--ip-count', 'ip_address_count', type=int, required=False, help=_IP_COUNT_HELP)
@click.pass_context
def add_nic(
    ctx,
    server_id: ServerId,
    network_id: Optional[NetworkId],
    ip_addresses: Sequence[Optional[str]],
    bandwidth: Optional[int],
    ip_address_count: Optional[int],
    wait: bool,
):
    """
    Add new network interface to a server.

    The interface goes either to a network of the project, given by `--network-id` with
    its addresses in `--ip`, or to the shared public network, given by `--bandwidth` with
    the number of its addresses in `--ip-count`. Options of the two kinds cannot be mixed.
    """
    _check_nic_kind(
        project_options={'network-id': network_id is not None, 'ip': bool(ip_addresses)},
        public_options={'bandwidth': bandwidth is not None, 'ip-count': ip_address_count is not None},
    )
    server_service = _get_server_serivce(ctx)
    nic_service = server_service.nics(server_id=server_id)
    service_resp = asyncio.run(
        nic_service.create(
            network_id=network_id,
            bandwidth=bandwidth,
            ip_addresses=ip_addresses,
            ip_address_count=ip_address_count,
            wait=wait,
        ),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def list_nic(ctx, server_id: ServerId):
    """Display all network interfaces of a server."""
    server_service = _get_server_serivce(ctx)
    nic_service = server_service.nics(server_id=server_id)
    service_resp = asyncio.run(nic_service.list())
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--nic-id', type=int, required=True, help='Network interface identifier.')
@click.pass_context
def get_nic(ctx, server_id: ServerId, nic_id: int):
    """Get information about a network interface."""
    server_service = _get_server_serivce(ctx)
    nic_service = server_service.nics(server_id=server_id)
    service_resp = asyncio.run(
        nic_service.get(nic_id=nic_id),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--nic-id', type=int, required=True, help='Network interface identifier.')
@click.option(
    '--bandwidth',
    type=int,
    required=False,
    help='New public network interface bandwidth in Mbps, must be a multiple of 10 Mbps.',
)
@click.option('--ip', 'ip_addresses', multiple=True, callback=parse_ip_addresses, help=_IP_HELP)
@click.option('--ip-count', 'ip_address_count', type=int, required=False, help=_IP_COUNT_HELP)
@click.pass_context
def edit_nic(
    ctx,
    server_id: ServerId,
    nic_id: int,
    bandwidth: Optional[int],
    ip_addresses: Sequence[Optional[str]],
    ip_address_count: Optional[int],
    wait: bool,
):
    """
    Change bandwidth or addresses of a network interface.

    `--ip` replaces the addresses of an interface in a network of the project;
    `--ip-count` sets the number of addresses of an interface in the shared public network.
    """
    if ip_addresses and ip_address_count is not None:
        raise ExclusiveOptionsError(['ip', 'ip-count'])
    if bandwidth is None and not ip_addresses and ip_address_count is None:
        raise click.UsageError('Specify at least one of: --bandwidth, --ip, --ip-count')

    server_service = _get_server_serivce(ctx)
    nic_service = server_service.nics(server_id=server_id)
    service_resp = asyncio.run(
        nic_service.update(
            nic_id=nic_id,
            bandwidth_mbps=bandwidth,
            ip_addresses=ip_addresses,
            ip_address_count=ip_address_count,
            wait=wait,
        ),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--nic-id', type=int, required=True, help='Network interface identifier.')
@click.pass_context
def delete_nic(ctx, server_id: ServerId, nic_id: int, wait: bool):
    """Remove a network interface from a server."""
    server_service = _get_server_serivce(ctx)
    nic_service = server_service.nics(server_id=server_id)
    service_resp = asyncio.run(nic_service.delete(nic_id=nic_id, wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def power_on(ctx, server_id: ServerId, wait: bool):
    """Power a server on."""
    power_service = _get_server_serivce(ctx).power(server_id=server_id)
    service_resp = asyncio.run(power_service.power_on(wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def power_off(ctx, server_id: ServerId, wait: bool):
    """Cut the power of a server without shutting its operating system down."""
    power_service = _get_server_serivce(ctx).power(server_id=server_id)
    service_resp = asyncio.run(power_service.power_off(wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def shutdown(ctx, server_id: ServerId, wait: bool):
    """Shut a server down through its operating system."""
    power_service = _get_server_serivce(ctx).power(server_id=server_id)
    service_resp = asyncio.run(power_service.shutdown(wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def reboot(ctx, server_id: ServerId, wait: bool):
    """Reboot a server through its operating system."""
    power_service = _get_server_serivce(ctx).power(server_id=server_id)
    service_resp = asyncio.run(power_service.reboot(wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def reset(ctx, server_id: ServerId, wait: bool):
    """Reset a server by power, without asking its operating system."""
    power_service = _get_server_serivce(ctx).power(server_id=server_id)
    service_resp = asyncio.run(power_service.reset(wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--name', required=True, help='Name of the snapshot.')
@click.pass_context
def create_snapshot(ctx, server_id: ServerId, name: str, wait: bool):
    """Create snapshot of a server."""
    server_service = _get_server_serivce(ctx)
    snapshot_service = server_service.snapshots(server_id=server_id)
    service_resp = asyncio.run(snapshot_service.create(name=name, wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def list_snapshot(ctx, server_id: ServerId):
    """Display all snapshots of a server."""
    server_service = _get_server_serivce(ctx)
    snapshot_service = server_service.snapshots(server_id=server_id)
    service_resp = asyncio.run(snapshot_service.list())
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--snapshot-id', type=int, required=True, help='Snapshot identifier.')
@click.pass_context
def get_snapshot(ctx, server_id: ServerId, snapshot_id: int):
    """Get information about a snapshot of a server."""
    server_service = _get_server_serivce(ctx)
    snapshot_service = server_service.snapshots(server_id=server_id)
    service_resp = asyncio.run(
        snapshot_service.get(snapshot_id=snapshot_id),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--snapshot-id', type=int, required=True, help='Snapshot identifier.')
@click.pass_context
def rollback_snapshot(ctx, server_id: ServerId, snapshot_id: int, wait: bool):
    """Rollback a server to a saved snapshot."""
    server_service = _get_server_serivce(ctx)
    snapshot_service = server_service.snapshots(server_id=server_id)
    service_resp = asyncio.run(
        snapshot_service.rollback(snapshot_id=snapshot_id, wait=wait),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--snapshot-id', type=int, required=True, help='Snapshot identifier.')
@click.pass_context
def delete_snapshot(ctx, server_id: ServerId, snapshot_id: int, wait: bool):
    """Remove a snapshot of a server."""
    server_service = _get_server_serivce(ctx)
    snapshot_service = server_service.snapshots(server_id=server_id)
    service_resp = asyncio.run(
        snapshot_service.delete(snapshot_id=snapshot_id, wait=wait),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def list_backup_storage(ctx, server_id: ServerId):
    """Display the backup storages available to a server and the limits of its backup schedule."""
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.storages())
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def get_backup(ctx, server_id: ServerId):
    """Get the state of the backup service of a server and its schedule."""
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.get())
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@schedule_file_option(_SCHEDULE_FILE_FLAG, _SCHEDULE_DEST, required=True)
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def enable_backup(ctx, server_id: ServerId, schedule: BackupScheduleEntity, wait: bool):
    """Enable the backup service of a server with the given schedule."""
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.enable(schedule, wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@schedule_file_option(_SCHEDULE_FILE_FLAG, _SCHEDULE_DEST, required=True)
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def set_backup_schedule(ctx, server_id: ServerId, schedule: BackupScheduleEntity, wait: bool):
    """Replace the whole backup schedule of a server with the given one."""
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.update(schedule, wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def disable_backup(ctx, server_id: ServerId, wait: bool):
    """Disable the backup service of a server; its restore points are deleted with it."""
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.disable(wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.pass_context
def list_restore_point(ctx, server_id: ServerId):
    """Display all backup restore points of a server."""
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.list_restore_points())
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--name', help='Name of the restore point.')
@click.pass_context
def create_restore_point(ctx, server_id: ServerId, name: Optional[str], wait: bool):
    """
    Take a backup copy of a server manually.

    With --wait the command prints the new restore point and fails with a non-zero exit
    code when the platform could not take the copy: the task completes either way,
    the outcome of the copy is the state of the restore point.
    """
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.create_restore_point(name=name, wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--restore-point-id', type=int, required=True, help=_RESTORE_POINT_ID_HELP)
@click.pass_context
def restore_backup(ctx, server_id: ServerId, restore_point_id: int, wait: bool):
    """Restore a server from its backup restore point, over the server itself."""
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.restore(restore_point_id, wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--restore-point-id', type=int, required=True, help=_RESTORE_POINT_ID_HELP)
@click.option(
    '--location',
    help='Where to create the new server (see "restore_location_ids" of "list-backup-storage"). '
    + 'Omitted, the location of the server.',
)
@click.pass_context
def restore_backup_nearby(
    ctx, server_id: ServerId, restore_point_id: int, location: Optional[str], wait: bool,
):
    """
    Restore a backup restore point of a server into a new server, keeping the server as it is.

    The new server shows up in "list"; the task does not name it.
    """
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(
        backup_service.restore_nearby(restore_point_id, location_id=location, wait=wait),
    )
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@wait_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--restore-point-id', type=int, required=True, help=_RESTORE_POINT_ID_HELP)
@click.pass_context
def delete_restore_point(ctx, server_id: ServerId, restore_point_id: int, wait: bool):
    """Remove a backup restore point of a server."""
    backup_service = _get_server_serivce(ctx).backup(server_id=server_id)
    service_resp = asyncio.run(backup_service.delete_restore_point(restore_point_id, wait=wait))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--name', required=True, help='Name of tag.')
@click.pass_context
def add_tag(ctx, server_id: ServerId, name: str):
    """Add tag to server."""
    server_service = _get_server_serivce(ctx)
    tag_service = server_service.tags(server_id=server_id)
    service_resp = asyncio.run(tag_service.create(name=name))
    echo(service_resp)


@server.command(cls=S2CTLCommand)
@output_option
@click.argument(SERVER_ID_ARG, required=True, callback=parse_server_id)
@click.option('--name', type=str, required=True, help='Name of tag.')
@click.pass_context
def delete_tag(ctx, server_id: ServerId, name: str):
    """Remove tag from server."""
    server_service = _get_server_serivce(ctx)
    tag_service = server_service.tags(server_id=server_id)
    service_resp = asyncio.run(
        tag_service.delete(name=name),
    )
    echo(service_resp)


def _check_nic_kind(*, project_options: Dict[str, bool], public_options: Dict[str, bool]) -> None:
    given_project = [name for name, given in project_options.items() if given]
    given_public = [name for name, given in public_options.items() if given]
    if given_project and given_public:
        raise ExclusiveOptionsError(given_project + given_public)


class ExclusiveOptionsError(click.UsageError):
    def __init__(
        self,
        exclusive_fields: List[str],
    ) -> None:
        msg = 'Only one exclusive field can be set at a time: {exclusive_fields}'.format(
            exclusive_fields=exclusive_fields,
        )
        super().__init__(msg)
