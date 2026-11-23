import socket

import pytest

from security import url_validation


@pytest.mark.parametrize("alias", ["::d818:3901", "64:ff9b::d818:3901"])
def test_public_dual_stack_and_duplicate_ipv4_alias(monkeypatch, alias):
    def addresses(host, port, *, type):
        assert host == "jobgen.ai"
        assert type == socket.SOCK_STREAM
        return [
            (socket.AF_INET6, type, 0, "", (alias, 0, 0, 0)),
            (socket.AF_INET, type, 0, "", ("216.24.57.1", 0)),
            (socket.AF_INET6, type, 0, "", ("2606:4700::1111", 0, 0, 0)),
        ]

    monkeypatch.setattr(url_validation.socket, "getaddrinfo", addresses)
    target = url_validation.validate_public_url("https://jobgen.ai/")
    assert target.resolved_ips == ("216.24.57.1", "2606:4700::1111")


@pytest.mark.parametrize("ip", [
    "127.255.0.1", "::1", "10.0.0.1", "172.16.0.1", "192.168.0.1", "169.254.169.254",
    "fe80::1", "fd00:ec2::254", "168.63.129.16", "100.100.100.200", "::ffff:127.0.0.1", "::10.0.0.1",
    "64:ff9b::7f00:0001", "64:ff9b::a9fe:a9fe",
])
def test_private_ip_blocks_even_with_public_ipv4(monkeypatch, ip):
    monkeypatch.setattr(url_validation, "_resolve", lambda _: ("216.24.57.1", ip))
    with pytest.raises(url_validation.URLValidationError) as error:
        url_validation.validate_public_url("https://public.example")
    assert error.value.code == "private_address_blocked"


@pytest.mark.parametrize("ip", ["::216.24.57.18", "64:ff9b::d818:3912", "100.64.0.1", "198.18.0.1"])
def test_non_public_answers_are_distinct(monkeypatch, ip):
    monkeypatch.setattr(url_validation, "_resolve", lambda _: ("216.24.57.1", ip))
    with pytest.raises(url_validation.URLValidationError) as error:
        url_validation.validate_public_url("https://public.example")
    assert error.value.code == "non_public_dns_answer"


def test_dns_failure_is_distinct_from_a_block(monkeypatch):
    def unresolved(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "unresolved")

    monkeypatch.setattr(url_validation.socket, "getaddrinfo", unresolved)
    with pytest.raises(url_validation.URLValidationError) as error:
        url_validation.validate_public_url("https://unresolvable.example")
    assert error.value.code == "dns_resolution_failed"
