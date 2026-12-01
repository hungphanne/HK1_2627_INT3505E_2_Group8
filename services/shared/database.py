"""Map SQLAlchemy models from the migration-owned PostgreSQL definitions."""
from threading import Lock
from sqlalchemy import MetaData, Table, create_engine, select, table
from sqlalchemy.orm import registry, sessionmaker


class Database:
    def __init__(self, url, schema, models):
        self.engine = create_engine(url, pool_pre_ping=True, hide_parameters=True,
                                    connect_args={"connect_timeout": 2})
        self.session = sessionmaker(self.engine)
        self.schema = schema
        self.models = models
        self._mapped = None
        self._mapping_lock = Lock()

    @property
    def orm(self):
        with self._mapping_lock:
            if self._mapped is None:
                self._mapped = self.map_models()
            return self._mapped

    def ping(self):
        with self.engine.connect() as connection:
            for name in self.models.values():
                connection.execute(select(1).select_from(table(name, schema=self.schema)).limit(0))

    def map_models(self):
        """Create an independent ORM registry for this app's schema."""
        mapping = registry(metadata=MetaData(schema=self.schema))
        with self.engine.connect() as connection:
            tables = {name: Table(name, mapping.metadata, autoload_with=connection,
                                  resolve_fks=False) for name in self.models.values()}
        classes = {}
        for model, name in self.models.items():
            mapped_class = type(model, (), {"__module__": __name__})
            mapping.map_imperatively(mapped_class, tables[name])
            classes[model] = mapped_class
        return classes
