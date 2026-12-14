"""Pytest 配置：把 src 目录加入模块搜索路径。

项目源码位于 src/，测试位于 tests/，两者平级。此文件让测试能
`import turzx_usb`、`import sd_theme` 等模块，无需修改 src 内部导入。
"""
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
