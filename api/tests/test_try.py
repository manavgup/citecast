def test_x(maker):
    from api.tests.making import manual

    maker.add(manual(60))
    maker.start(minutes=6)
    n = maker.work()
    m = maker.making
    import json

    print(n, json.dumps({k: v for k, v in m.items() if k != "outline"}, indent=1)[:3000])
    print(json.dumps(m["outline"])[:1500])
    maker.approve("outline")
    print(maker.work())
    m = maker.making
    print(m["status"], m["needs"], m["chapters"], m["outline"]["notes"])
    for l in maker.lines[:8]:
        print(l["state"], l["speaker_id"], maker.text(l), l["problems"], l["warnings"])
    maker.publish()
    print(maker.http.get("/episodes").json())
