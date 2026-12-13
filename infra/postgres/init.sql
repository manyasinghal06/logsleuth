CREATE TABLE inventory (
    item_id  INTEGER PRIMARY KEY,
    name     TEXT    NOT NULL,
    quantity INTEGER NOT NULL
);

INSERT INTO inventory (item_id, name, quantity) VALUES
    (1, 'keyboard', 25),
    (2, 'mouse', 40),
    (3, 'monitor', 0),
    (4, 'webcam', 15),
    (5, 'headset', 8),
    (6, 'laptop stand', 30);