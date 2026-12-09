"""Atomic persistence shared by reviewed imports and repository publication."""

from django.db import connection, transaction
from .catalog import model_key
from .kinds import MODEL


def lock_metadata_publication(kind=MODEL):
    """Serialize CSV bootstrap checks with repository publication of one kind."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [kind.publish_lock_id])


@transaction.atomic
def write_tables(tables, wipe=False, kind=MODEL, removed=()):
    """Write the rows of core ``to_tables`` for one document kind.

    ``removed`` is (domain, identifier) pairs whose records leave the tables in
    the same transaction (a benchmark that left its file).
    """
    root = kind.document_key
    if not tables[root]:
        raise ValueError("Refusing to write an empty metadata catalog")
    record_model = kind.tables[root][0]
    if wipe:
        record_model.objects.all().delete()
    # Removed records go first: a renamed key may keep the alias of the old key.
    for domain, identifier in removed:
        record_model.objects.filter(
            domain__iexact=domain, identifier__iexact=identifier
        ).delete()
    records = {}
    for row in tables[root]:
        values = dict(row)
        domain, identifier = values.pop("domain"), values.pop("identifier")
        record = (
            record_model.objects.select_for_update()
            .filter(domain__iexact=domain, identifier__iexact=identifier)
            .first()
        )
        if record is None:
            record = record_model(domain=domain, identifier=identifier)
        record.domain, record.identifier = domain, identifier
        for field, value in values.items():
            setattr(record, field, value)
        record.save()
        records[model_key(domain, identifier)] = record
    for name, (model, _) in kind.tables.items():
        if name == root:
            continue
        model.objects.filter(record__in=records.values()).delete()
        children = []
        for row in tables[name]:
            values = dict(row)
            key = model_key(values.pop("domain"), values.pop("identifier"))
            children.append(model(record=records[key], **values))
        model.objects.bulk_create(children)
