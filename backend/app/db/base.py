"""SQLAlchemy 2.0 声明式基类。所有 ORM 模型都继承 Base"""
# 此文件作用：把你的 Python 类和数据库表绑定在一起；后续 `Base.metadata` 会收集全部表信息，给 Alembic 迁移、建表使用。

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
