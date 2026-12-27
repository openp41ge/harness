"""The images the harness pulled, removed once nothing needs them (harness/images.py)."""
from harness.images import Pulled

OLD = "registry.example.com/shop/logs@sha256:" + "a" * 64
NEW = "registry.example.com/shop/logs@sha256:" + "b" * 64
OTHER = "registry.example.com/other/tool@sha256:" + "c" * 64


def test_only_images_no_set_names_are_removed(tmp_path):
    pulled = Pulled(tmp_path)
    for ref in (OLD, NEW, OTHER):
        pulled.add(ref)
    pulled.add(NEW)
    removed = []
    gone = pulled.tidy({NEW, OTHER}, lambda ref: removed.append(ref) or True)
    assert gone == removed == [OLD]
    assert pulled.list() == [NEW, OTHER]
    assert Pulled(tmp_path).list() == [NEW, OTHER]  # kept in its state folder


def test_an_image_still_used_is_kept_and_tried_again(tmp_path):
    pulled = Pulled(tmp_path)
    pulled.add(OLD)
    assert pulled.tidy(set(), lambda ref: False) == []
    assert pulled.list() == [OLD]

    def fails(ref):
        raise RuntimeError("Docker went away")

    assert pulled.tidy(set(), fails) == [] and pulled.list() == [OLD]
    assert pulled.tidy(set(), lambda ref: True) == [OLD] and pulled.list() == []


def test_images_it_didnt_pull_are_never_considered(tmp_path):
    pulled = Pulled(tmp_path)
    asked = []
    assert pulled.tidy(set(), lambda ref: asked.append(ref) or True) == [] and asked == []


def test_the_launcher_removes_an_image_only_once_no_container_is_made_from_it():
    from types import SimpleNamespace

    from harness.launcher import Launcher

    class NotFound(Exception):
        pass

    class Images:
        def __init__(self):
            self.held = {OLD: SimpleNamespace(id="sha256:old")}
            self.removed = []

        def get(self, ref):
            if ref not in self.held:
                raise NotFound(ref)
            return self.held[ref]

        def remove(self, ref):
            self.removed.append(ref)
            del self.held[ref]

    containers = [SimpleNamespace(attrs={"Image": "sha256:old"})]
    launcher = object.__new__(Launcher)
    launcher.docker = SimpleNamespace(errors=SimpleNamespace(ImageNotFound=NotFound, APIError=RuntimeError))
    launcher.client = SimpleNamespace(images=Images(), containers=SimpleNamespace(list=lambda all: containers))
    assert launcher.remove_image(OLD) is False and launcher.client.images.removed == []  # a container still uses it
    containers.clear()
    assert launcher.remove_image(OLD) is True and launcher.client.images.removed == [OLD]
    assert launcher.remove_image(OLD) is True  # already gone
