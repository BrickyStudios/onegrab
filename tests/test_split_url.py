"""Tests for split_url."""

from __future__ import annotations

from onegrab.sharepoint import split_url


def test_split_url_root_site() -> None:
    tenant, web, folder = split_url("https://tenant.sharepoint.com")
    assert tenant == "https://tenant.sharepoint.com"
    assert web == ""
    assert folder == ""

    tenant, web, folder = split_url("https://tenant.sharepoint.com/")
    assert tenant == "https://tenant.sharepoint.com"
    assert web == ""
    assert folder == ""


def test_split_url_sites_x() -> None:
    tenant, web, folder = split_url("https://tenant.sharepoint.com/sites/X")
    assert tenant == "https://tenant.sharepoint.com"
    assert web == "/sites/X"
    assert folder == ""

    tenant, web, folder = split_url("https://tenant.sharepoint.com/sites/X/")
    assert tenant == "https://tenant.sharepoint.com"
    assert web == "/sites/X"
    assert folder == ""


def test_split_url_sites_with_file_and_query() -> None:
    url = "https://tenant.sharepoint.com/sites/X/SiteAssets/Nb/Sec.one?web=1"
    tenant, web, folder = split_url(url)
    assert tenant == "https://tenant.sharepoint.com"
    assert web == "/sites/X"
    assert folder == "SiteAssets/Nb/Sec.one"


def test_split_url_sharing_prefix() -> None:
    url = "https://tenant.sharepoint.com/:o:/r/sites/X/SiteAssets/Nb"
    tenant, web, folder = split_url(url)
    assert tenant == "https://tenant.sharepoint.com"
    assert web == "/sites/X"
    assert folder == "SiteAssets/Nb"

    url_s = "https://tenant.sharepoint.com/:u:/s/sites/X/SiteAssets/Nb"
    tenant, web, folder = split_url(url_s)
    assert tenant == "https://tenant.sharepoint.com"
    assert web == "/sites/X"
    assert folder == "SiteAssets/Nb"


def test_split_url_personal() -> None:
    url = "https://tenant.sharepoint.com/personal/a_b_c/Documents/Nb"
    tenant, web, folder = split_url(url)
    assert tenant == "https://tenant.sharepoint.com"
    assert web == "/personal/a_b_c"
    assert folder == "Documents/Nb"


def test_split_url_layouts_doc_aspx() -> None:
    url = "https://tenant.sharepoint.com/_layouts/15/Doc.aspx?x=1"
    tenant, web, folder = split_url(url)
    assert tenant == "https://tenant.sharepoint.com"
    assert web == ""
    assert folder == ""

    url_site = "https://tenant.sharepoint.com/sites/X/_layouts/15/Doc.aspx?sourcedoc={123}"
    tenant, web, folder = split_url(url_site)
    assert tenant == "https://tenant.sharepoint.com"
    assert web == "/sites/X"
    assert folder == ""


def test_split_url_encoded_spaces() -> None:
    url = "https://tenant.sharepoint.com/sites/X/Shared%20Documents/My%20Notebook"
    tenant, web, folder = split_url(url)
    assert tenant == "https://tenant.sharepoint.com"
    assert web == "/sites/X"
    assert folder == "Shared Documents/My Notebook"
