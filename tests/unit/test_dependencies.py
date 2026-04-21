import typing

import pytest
from fastapi import HTTPException
from fastapi.params import Depends

from src.app.api.dependencies import AuthDep, SessionDep, verify_api_key
from src.app.database import get_session


class TestVerifyApiKey:
    async def test_correct_key_passes(self):
        # API_KEY is set to "test-api-key-12345" via pytest-env
        await verify_api_key(x_api_key="test-api-key-12345")

    async def test_wrong_key_raises_401(self):
        with pytest.raises(HTTPException) as exc:
            await verify_api_key(x_api_key="wrong-key")
        assert exc.value.status_code == 401
        assert exc.value.detail == "Invalid API key"

    async def test_empty_key_raises_401(self):
        with pytest.raises(HTTPException) as exc:
            await verify_api_key(x_api_key="")
        assert exc.value.status_code == 401

    async def test_key_is_case_sensitive(self):
        with pytest.raises(HTTPException):
            await verify_api_key(x_api_key="TEST-API-KEY-12345")

    def test_session_dep_wraps_get_session(self):
        args = typing.get_args(SessionDep)
        depends_arg = args[1]
        assert isinstance(depends_arg, Depends)
        assert depends_arg.dependency is get_session

    def test_auth_dep_return_type_is_none(self):
        args = typing.get_args(AuthDep)
        assert args[0] is type(None)
