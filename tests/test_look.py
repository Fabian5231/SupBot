from app.look import clean, look, pieces


def test_bekannte_namen_und_einheiten():
    assert look({"id": 3, "name": "Omega 3", "unit": "Kapsel"})["shape"] == "softgel"
    assert look({"id": 2, "name": "Daily Vitamins", "unit": "Kapsel"})["shape"] == "softgel"
    assert look({"id": 1, "name": "Creatine", "unit": "Tablette"})["shape"] == "oblong"
    assert look({"id": 1, "name": "Creatin Pulver", "unit": "Gramm"})["shape"] == "pulver"
    assert look({"id": 9, "name": "Irgendwas", "unit": "Tropfen"})["shape"] == "tropfen"


def test_eigene_wahl_gewinnt_ungueltiges_nicht():
    sup = {"id": 1, "name": "Omega 3", "unit": "Kapsel", "shape": "tablette", "color": "#112233", "color2": "rot"}
    result = look(sup)
    assert (result["shape"], result["color"]) == ("tablette", "#112233")
    assert result["color2"].startswith("#")


def test_formularwerte():
    assert clean("kapsel", " #AABBCC ", '#fff"><script>') == ("kapsel", "#aabbcc", "")
    assert clean("wuerfel", "", "") == ("", "", "")


def test_stueckzahl():
    assert pieces(3, "Tablette") == 3
    assert pieces(0.5, "Tablette") == 1
    assert pieces(40, "Kapsel") == 6
    assert pieces(5, "Gramm") == 1
