-- Questions of each guest network address for one day. Holds a keyed code, never the address itself.
CREATE TABLE IF NOT EXISTS guest_address_usage (
    day date NOT NULL,
    address text NOT NULL,
    questions integer NOT NULL CHECK (questions > 0),
    PRIMARY KEY (day, address)
);
