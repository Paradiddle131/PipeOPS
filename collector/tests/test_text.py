import pytest

from pipeops.text import without_values


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("Key (name, id)=(Jan (jr), 7) already exists.", "Key (name, id)=(…) already exists."),
        ("Key (name)=(Jan Jans", "Key (name)=(…"),
        ("Failing row contains (7, Jan, 1980-01-01).", "Failing row contains (…)."),
        ('invalid input syntax for type date: "Jan"\nLINE', "invalid input syntax for type date: …\nLINE"),
        ("Could not parse 'Jan' as DATE", "Could not parse … as DATE"),
        ("Bad double value: Jan", "Bad double value: …"),
        ("could not convert string to float: 'Jan'", "could not convert string to float: …"),
        ("[SQL: insert into t] [parameters: ('Jan',)]", "[SQL: insert into t] [parameters: …"),
        ("no account for jan.jansen@mail.example.com yet", "no account for … yet"),
        ("Could not convert string 'Jan' to INT32", "Could not convert string … to INT32"),
        ("Numeric value 'Jan' is not recognized", "Numeric value … is not recognized"),
        ('constraint violation: duplicate key "Jan"', "constraint violation: duplicate key …"),
        ('column "revenue" does not exist', 'column "revenue" does not exist'),
        ("Got 3 results, configured to fail if != 0", "Got 3 results, configured to fail if != 0"),
    ],
)  # fmt: skip
def test_an_error_keeps_its_meaning_and_loses_the_data_it_quotes(said, kept):
    assert without_values(said) == kept
