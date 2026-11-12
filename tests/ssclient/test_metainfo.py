import pytest

from ssclient.metainfo import ApplicationsService, BackupStoragesService, ImagesService, LocationsService

APPLICATIONS_PATH = 'api/v1/applications'

LOCATIONS_PATH = 'api/v1/locations'

IMAGES_PATH = 'api/v1/images'

# Формы `VstackLocation` и `VstackImage` контракта целиком: сервис снимает конверт
# ответа и отдаёт сущность как есть, ничего из неё не вычитая.
LOCATION_ENTITY = {
    'id': 'ds1',
    'system_volume_min': 25600,
    'additional_volume_min': 1024,
    'volume_max': 2048000,
    'windows_system_volume_min': 51200,
    'bandwidth_min': 10,
    'bandwidth_max': 1000,
    'cpu_quantity_options': [1, 2, 4],
    'ram_size_options': [512, 1024, 2048],
    'multiple_ips': True,
    'max_ipv4_per_nic': 8,
    'public_network_pool': [
        {'prefix_length': 29, 'cluster_type_id': 2, 'free': 4},
        {'prefix_length': 28, 'cluster_type_id': 2, 'free': 0},
    ],
}

IMAGE_ENTITY = {
    'id': 'ds1i123',
    'location_id': 'ds1',
    'type': 'Ubuntu',
    'os_version': '22.04',
    'architecture': 'X64',
    'allow_ssh_keys': True,
}


async def test_locations_catalog_is_unwrapped(fake_http_client):
    fake_http_client.on('GET', LOCATIONS_PATH, {'locations': [LOCATION_ENTITY]})

    locations = await LocationsService(fake_http_client).get()

    assert fake_http_client.paths('GET') == [LOCATIONS_PATH]
    assert locations == [LOCATION_ENTITY]


async def test_images_catalog_is_unwrapped(fake_http_client):
    fake_http_client.on('GET', IMAGES_PATH, {'images': [IMAGE_ENTITY]})

    images = await ImagesService(fake_http_client).get()

    assert fake_http_client.paths('GET') == [IMAGES_PATH]
    assert images == [IMAGE_ENTITY]


async def test_images_catalog_is_filtered_by_the_location_of_the_contract(fake_http_client):
    expected_path = '{path}?location_id=ds1'.format(path=IMAGES_PATH)
    fake_http_client.on('GET', expected_path, {'images': [IMAGE_ENTITY]})

    await ImagesService(fake_http_client).get(location_id='ds1')

    assert fake_http_client.paths('GET') == [expected_path]


APPLICATION_ENTITY = {
    'id': 'docker',
    'location_id': 'am2',
    'images': ['ubuntu-22-04', 'debian-12'],
}


async def test_applications_catalog_is_unwrapped(fake_http_client):
    fake_http_client.on('GET', APPLICATIONS_PATH, {'applications': [APPLICATION_ENTITY]})

    applications = await ApplicationsService(fake_http_client).list()

    assert fake_http_client.paths('GET') == [APPLICATIONS_PATH]
    assert applications == [APPLICATION_ENTITY]


# Все три фильтра каталога приложений publisher принимает строками и по отдельности:
# `location_id` разворачивается в перечисление локаций, `application_id` и `image_id`
# сверяются на точное совпадение.
_FILTER_CASES = (
    ({}, APPLICATIONS_PATH),
    ({'location_id': 'am2'}, '{path}?location_id=am2'.format(path=APPLICATIONS_PATH)),
    ({'application_id': 'docker'}, '{path}?application_id=docker'.format(path=APPLICATIONS_PATH)),
    ({'image_id': 'ubuntu-22-04'}, '{path}?image_id=ubuntu-22-04'.format(path=APPLICATIONS_PATH)),
)


@pytest.mark.parametrize('filters,expected_path', _FILTER_CASES)
async def test_applications_catalog_is_filtered_by_the_query_of_the_contract(
    fake_http_client, filters, expected_path,
):
    fake_http_client.on('GET', expected_path, {'applications': [APPLICATION_ENTITY]})

    await ApplicationsService(fake_http_client).list(**filters)

    assert fake_http_client.paths('GET') == [expected_path]


BACKUP_STORAGES_PATH = 'api/v1/backup/storages'

# Хранилище без `name` и `description`: publisher не отдаёт поля со значением `null`.
BACKUP_STORAGES = {
    'storages': [{
        'id': 5,
        'sort_order': 1,
        'price_per_gb': 1.5,
        'location_id': 'ds1',
        'restore_location_ids': ['ds1', 'ds2'],
    }],
    'limits': {
        'schedule_window_from_hour': 0,
        'schedule_window_to_hour': 6,
        'daily': {'max_keep': 14, 'default_keep': 7},
        'weekly': {'max_keep': 0, 'default_keep': 0},
        'monthly': {'max_keep': 0, 'default_keep': 0},
    },
}

_BACKUP_STORAGES_CASES = (
    ({'location_id': 'ds1'}, '{path}?location_id=ds1'.format(path=BACKUP_STORAGES_PATH)),
    (
        {'location_id': 'ds1', 'image_id': 'ds1i123'},
        '{path}?location_id=ds1&image_id=ds1i123'.format(path=BACKUP_STORAGES_PATH),
    ),
)


@pytest.mark.parametrize('filters,expected_path', _BACKUP_STORAGES_CASES)
async def test_backup_storages_for_order_are_read_by_location_and_image(
    fake_http_client, filters, expected_path,
):
    fake_http_client.on('GET', expected_path, BACKUP_STORAGES)

    storages = await BackupStoragesService(fake_http_client).list(**filters)

    assert fake_http_client.paths('GET') == [expected_path]
    assert storages == BACKUP_STORAGES
