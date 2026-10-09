"""退役旧布局与编译缓存；私有派生快照存在时禁止升级。

降级仅恢复表结构，不恢复删除的数据。生产执行必须单独确认。
"""

import sqlalchemy as sa
from alembic import op

revision = "261008_retire_layout"
down_revision = "261007_plan_documents"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # 在检查与删列之间阻止旧进程并发写入派生快照。
        op.execute("LOCK TABLE structure_snapshots IN ACCESS EXCLUSIVE MODE")
    snapshots = sa.table(
        "structure_snapshots",
        sa.column("source_structure_snapshot_id", sa.String()),
        sa.column("created_by_user_id", sa.String()),
        sa.column("edit_revision", sa.Integer()),
        sa.column("edit_request_id", sa.String()),
        sa.column("edit_operations", sa.JSON()),
    )
    for row in bind.execute(sa.select(snapshots)).mappings():
        if (
            row["source_structure_snapshot_id"] is not None
            or row["created_by_user_id"] is not None
            or row["edit_revision"] != 0
            or row["edit_request_id"] is not None
            or row["edit_operations"] is not None
        ):
            raise RuntimeError(
                "M3 迁移停止：存在私有或改墙派生快照；须先确认数据处置，禁止自动公开或删除"
            )
    # 所有破坏性操作都在检查通过以后执行。
    for name in (
        "furniture_layout_overrides",
        "compiled_scene_artifacts",
        "preview_computation_cache",
        "render_binding_preparation_snapshots",
    ):
        op.drop_table(name)
    op.drop_index(
        "ix_structure_snapshots_created_by_user_id",
        table_name="structure_snapshots",
    )
    op.drop_index(
        "ix_structure_snapshots_source_structure_snapshot_id",
        table_name="structure_snapshots",
    )
    with op.batch_alter_table("structure_snapshots") as batch_op:
        batch_op.drop_constraint(
            "uq_structure_snapshots_user_edit_request",
            type_="unique",
        )
        batch_op.drop_constraint(
            "fk_structure_snapshots_created_by_user",
            type_="foreignkey",
        )
        batch_op.drop_constraint(
            "fk_structure_snapshots_source_structure_snapshot",
            type_="foreignkey",
        )
        batch_op.drop_column("edit_operations")
        batch_op.drop_column("edit_request_id")
        batch_op.drop_column("edit_revision")
        batch_op.drop_column("created_by_user_id")
        batch_op.drop_column("source_structure_snapshot_id")


def downgrade():
    # 只恢复历史结构；已删除的缓存与覆盖数据无法通过降级恢复。
    with op.batch_alter_table("structure_snapshots") as batch_op:
        batch_op.add_column(
            sa.Column(
                "source_structure_snapshot_id",
                sa.String(length=36),
                nullable=True,
            )
        )
        batch_op.add_column(sa.Column("created_by_user_id", sa.String(length=36), nullable=True))
        batch_op.add_column(
            sa.Column(
                "edit_revision",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            )
        )
        batch_op.add_column(sa.Column("edit_request_id", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("edit_operations", sa.JSON(), nullable=True))
        batch_op.create_foreign_key(
            "fk_structure_snapshots_source_structure_snapshot",
            "structure_snapshots",
            ["source_structure_snapshot_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_structure_snapshots_created_by_user",
            "users",
            ["created_by_user_id"],
            ["id"],
        )
        batch_op.create_unique_constraint(
            "uq_structure_snapshots_user_edit_request",
            ["created_by_user_id", "edit_request_id"],
        )

    op.create_index(
        "ix_structure_snapshots_source_structure_snapshot_id",
        "structure_snapshots",
        ["source_structure_snapshot_id"],
    )
    op.create_index(
        "ix_structure_snapshots_created_by_user_id",
        "structure_snapshots",
        ["created_by_user_id"],
    )
    op.create_table(
        "furniture_layout_overrides",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("structure_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("structure_hash", sa.String(length=64), nullable=False),
        sa.Column("layout_revision", sa.Integer(), nullable=False),
        sa.Column("overrides", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_furniture_layout_override_user",
        ),
        sa.ForeignKeyConstraint(
            ["structure_snapshot_id"],
            ["structure_snapshots.id"],
            name="fk_furniture_layout_override_snapshot",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "structure_snapshot_id",
            name="uq_furniture_layout_override_scope",
        ),
    )
    op.create_index(
        "ix_furniture_layout_overrides_snapshot",
        "furniture_layout_overrides",
        ["structure_snapshot_id"],
    )
    op.add_column(
        "furniture_layout_overrides",
        sa.Column(
            "solver_version",
            sa.String(length=64),
            nullable=False,
            server_default="",
        ),
    )
    op.create_table(
        "compiled_scene_artifacts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("scene_spec_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("artifact_kind", sa.String(length=32), nullable=False),
        sa.Column("compiler_version", sa.String(length=64), nullable=False),
        sa.Column("scene_spec_content_hash", sa.String(length=64), nullable=False),
        sa.Column("asset_bindings_hash", sa.String(length=64), nullable=False),
        sa.Column("compile_input_hash", sa.String(length=64), nullable=False),
        sa.Column("glb_object_path", sa.String(length=512), nullable=False),
        sa.Column("glb_content_hash", sa.String(length=64), nullable=False),
        sa.Column("glb_byte_size", sa.Integer(), nullable=False),
        sa.Column("glb_content_type", sa.String(length=128), nullable=False),
        sa.Column("manifest_object_path", sa.String(length=512), nullable=False),
        sa.Column("manifest_canonical_json", sa.Text(), nullable=False),
        sa.Column("manifest_content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["scene_spec_snapshot_id"],
            ["scene_spec_snapshots.id"],
        ),
        sa.UniqueConstraint(
            "scene_spec_snapshot_id",
            "artifact_kind",
            "compiler_version",
            name="uq_compiled_scene_artifacts_snapshot_kind_version",
        ),
    )
    op.create_index(
        "ix_compiled_scene_artifacts_tenant_id",
        "compiled_scene_artifacts",
        ["tenant_id"],
    )
    op.create_index(
        "ix_compiled_scene_artifacts_tenant_snapshot",
        "compiled_scene_artifacts",
        ["tenant_id", "scene_spec_snapshot_id"],
    )
    op.create_table(
        "render_binding_preparation_snapshots",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("identity_user_id", sa.String(length=36), nullable=True),
        sa.Column("structure_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("structure_hash", sa.String(length=64), nullable=False),
        sa.Column("layout_revision", sa.Integer(), nullable=False),
        sa.Column("solver_version", sa.String(length=64), nullable=False),
        sa.Column("style_template_id", sa.String(length=36), nullable=True),
        sa.Column("style_kit_content_hash", sa.String(length=64), nullable=True),
        sa.Column("resolver_context_hash", sa.String(length=64), nullable=False),
        sa.Column("slot_bindings_json", sa.JSON(), nullable=False),
        sa.Column("structure_room_ids", sa.JSON(), nullable=True),
        sa.Column("binding_set_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_render_job_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_render_binding_prep_tenant",
        "render_binding_preparation_snapshots",
        ["tenant_id", "structure_snapshot_id"],
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_render_binding_prep_expires_at "
        "ON render_binding_preparation_snapshots (expires_at)"
    )
    # 谓词 2：已消费且超保留期 → updated_at 为首列（范围条件），consumed 为过滤条件
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_render_binding_prep_consumed_updated "
        "ON render_binding_preparation_snapshots "
        "(updated_at, consumed_render_job_id)"
    )
    op.create_table(
        "preview_computation_cache",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
