-- Questions asked without signing in, one row for each day in Vietnam.
CREATE TABLE IF NOT EXISTS guest_usage (
    day date PRIMARY KEY,
    questions integer NOT NULL CHECK (questions >= 0)
);
