"""AI-owned PostgreSQL camera configuration persistence.

Runtime ownership must serialize CRUD with start/test; revisions alone are not
capture locks. This module intentionally exposes no HTTP endpoints.
"""

import os
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from camera_control.configuration import CameraConfiguration


class CameraStorageError(RuntimeError):
    pass


class CameraConflict(CameraStorageError):
    pass


PUBLIC_COLUMNS = (
    "id, name, kind, usb_index, rtsp_host, rtsp_port, revision, created_at, updated_at"
)


class CameraRepository:
    def _execute(self, sql, parameters=(), *, many=False):
        try:
            with psycopg.connect(
                os.environ["DATABASE_URL"], connect_timeout=5,
                options="-c statement_timeout=5000 -c lock_timeout=3000",
                row_factory=dict_row,
            ) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(sql, parameters)
                    return cursor.fetchall() if many else cursor.fetchone()
        except (psycopg.Error, KeyError):
            # Driver messages may contain credentials or SQL parameter values.
            raise CameraStorageError("Camera configuration storage unavailable") from None

    def list(self):
        return self._execute(
            f"SELECT {PUBLIC_COLUMNS}, "
            "(d.camera_id = camera_configurations.id) AS is_default "
            "FROM camera_configurations LEFT JOIN camera_default_profile d ON d.singleton "
            "ORDER BY created_at, id",
            many=True,
        )

    def default_id(self):
        row = self._execute(
            "SELECT camera_id FROM camera_default_profile WHERE singleton = TRUE",
        )
        return row["camera_id"] if row else None

    def set_default(self, camera_id):
        """Atomically replace the singleton selection and return its public ID."""
        row = self._execute(
            "UPDATE camera_default_profile SET camera_id = %s WHERE singleton = TRUE "
            "AND (%s::uuid IS NULL OR EXISTS "
            "(SELECT 1 FROM camera_configurations c WHERE c.id = %s)) "
            "RETURNING camera_id",
            (camera_id, camera_id, camera_id),
        )
        if row is None:
            raise CameraConflict("Camera profile changed or no longer exists")
        return row["camera_id"]

    def get(self, camera_id: UUID):
        return self._execute(
            f"SELECT {PUBLIC_COLUMNS} FROM camera_configurations WHERE id = %s",
            (camera_id,),
        )

    def load_configuration(self, camera_id: UUID):
        """Internal only. Ciphertext must never appear in responses or logs."""
        row = self._execute(
            "SELECT name, kind, usb_index, rtsp_host, rtsp_port, source_ciphertext "
            "FROM camera_configurations WHERE id = %s", (camera_id,),
        )
        return CameraConfiguration(**row) if row else None

    @staticmethod
    def _values(config: CameraConfiguration):
        return (config.name, config.kind, config.usb_index, config.rtsp_host,
                config.rtsp_port, config.source_ciphertext)

    def create(self, config: CameraConfiguration, identity=None):
        return self._execute(
            "INSERT INTO camera_configurations "
            "(id, name, kind, usb_index, rtsp_host, rtsp_port, source_ciphertext) "
            f"VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {PUBLIC_COLUMNS}",
            (identity or uuid4(), *self._values(config)),
        )

    def replace(self, camera_id: UUID, revision: int, config: CameraConfiguration):
        row = self._execute(
            "UPDATE camera_configurations SET name = %s, kind = %s, usb_index = %s, "
            "rtsp_host = %s, rtsp_port = %s, source_ciphertext = %s, "
            "revision = revision + 1, updated_at = CURRENT_TIMESTAMP "
            f"WHERE id = %s AND revision = %s RETURNING {PUBLIC_COLUMNS}",
            (*self._values(config), camera_id, revision),
        )
        if row is None:
            raise CameraConflict("Camera configuration changed or no longer exists")
        return row

    def delete(self, camera_id: UUID, revision: int):
        row = self._execute(
            "DELETE FROM camera_configurations WHERE id = %s AND revision = %s RETURNING id",
            (camera_id, revision),
        )
        if row is None:
            raise CameraConflict("Camera configuration changed or no longer exists")
        return row
