"""HTTP 接口层：只做协议转换与校验，不含业务判断（§4.3）。"""

from __future__ import annotations

from mindmath.api.app import create_app

__all__ = ["create_app"]
