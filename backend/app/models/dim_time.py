from sqlalchemy import Column, Integer, Date, Integer as IntCol
from app.database import Base


class DimTime(Base):
    __tablename__ = "dim_time"

    id = Column(IntCol, primary_key=True, index=True)
    date = Column(Date, unique=True, nullable=False)

    year = Column(IntCol, nullable=False)
    month = Column(IntCol, nullable=False)
    week = Column(IntCol, nullable=False)
    day = Column(IntCol, nullable=False)
    day_of_week = Column(IntCol, nullable=False)
    hour = Column(IntCol, nullable=True)