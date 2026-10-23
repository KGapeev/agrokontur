"""Общая загрузка боевых файлов: один раз на прогон, без сети."""

import pytest

from agrokontur.geo.contours import catalog
from agrokontur.ingest.registry_files import registry_paths
from agrokontur.ingest.spark import load_companies, sample_path_near
from agrokontur.ingest.subjects import alias_index


@pytest.fixture(scope="session")
def real_company_bundle():
    paths = registry_paths()
    if paths is None:
        pytest.skip("файлы реестра не лежат в data/raw")
    sample = sample_path_near(paths[1])
    if sample is None:
        pytest.skip("нет файла выборки")
    book = catalog()
    return load_companies(paths[1], book, alias_index(book))
