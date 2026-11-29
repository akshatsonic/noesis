from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('portal', '0002_evidence_evidencevector_ontologyversion_and_more')]

    # Keep old local tables for recovery, but remove them from Django's active
    # model state. The live graph and vector path now uses Memgraph only.
    operations = [migrations.SeparateDatabaseAndState(
        state_operations=[
            migrations.DeleteModel(name='SourceClaim'),
            migrations.DeleteModel(name='EvidenceVector'),
            migrations.DeleteModel(name='RDFStatement'),
            migrations.DeleteModel(name='Evidence'),
        ],
        database_operations=[],
    )]
