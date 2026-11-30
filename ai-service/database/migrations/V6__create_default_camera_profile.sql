-- One globally selected profile; deleting the profile resets the selection.
CREATE TABLE camera_default_profile (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    camera_id UUID REFERENCES camera_configurations(id) ON DELETE SET NULL
);

INSERT INTO camera_default_profile (singleton, camera_id) VALUES (TRUE, NULL);
