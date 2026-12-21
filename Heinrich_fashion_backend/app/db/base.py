from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Metadata base; business models will be added from confirmed schema inputs."""

