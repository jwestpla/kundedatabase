from kundedb import kommuner


def test_current_old_and_padded_numbers():
    assert kommuner.lookup("4020").name == "Midt-Telemark"
    assert kommuner.lookup("3817").nr == "4020"  # old Midt-Telemark number (2020–2023)
    assert kommuner.lookup("0821").nr == "4020"  # Bø i Telemark before 2020
    assert kommuner.lookup("301").name == "Oslo"  # zero-padded
    assert kommuner.lookup("0214").nr == "3218"  # Ås, old Akershus number
    assert kommuner.lookup("9999") is None and kommuner.lookup("") is None and kommuner.lookup(None) is None


def test_same_names_get_the_county():
    assert kommuner.name("3114") == "Våler (Østfold)" and kommuner.name("3419") == "Våler (Innlandet)"
    assert kommuner.name("4020") == "Midt-Telemark"
    assert kommuner.by_label("våler (østfold)").nr == "3114"
    labels = [k.label for k in kommuner.all_kommuner()]
    assert len(labels) == 357 and len(set(labels)) == 357
