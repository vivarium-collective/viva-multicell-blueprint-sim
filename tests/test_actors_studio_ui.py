from pathlib import Path

STATIC = (Path(__file__).resolve().parent.parent
          / "viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html")


def test_studio_page_has_actors_panel_and_compile_wiring():
    html = STATIC.read_text()
    assert 'id="actors-panel"' in html
    assert "/compile" in html and "/actors" in html
    assert "render(" in html


def test_studio_has_reusable_json_panel_used_by_spec_viewer():
    html = STATIC.read_text()
    # one reusable JSON panel
    assert "function jsonPanel(" in html
    # the spec viewer renders THROUGH it (no duplicate copy/download logic)
    assert "jsonPanel(" in html
    # behavior preserved: JSON stringify + copy + download still present
    assert "JSON.stringify(" in html
    assert "Copy" in html and "Download .json" in html


def test_actor_card_has_json_view():
    html = STATIC.read_text()
    # a per-actor JSON affordance wired through the reusable panel
    assert 'data-act="json"' in html            # the card action
    assert "actor-json" in html                  # the JSON host marker on a card


def test_blueprint_json_mirror_from_yaml():
    html = STATIC.read_text()
    assert "blueprint-json" in html             # the mirror host/button marker
    assert "jsyaml.load(" in html               # mirror derives from the edited YAML
    # parse errors are shown, not thrown
    assert "catch" in html


def test_capability_and_adhesion_help():
    html = STATIC.read_text()
    # a single schema object describes every verb's meaning + params
    assert "CAP_SCHEMA" in html
    for v in ("chemotaxis", "secretes", "consumes", "kills", "becomes", "recruited"):
        assert v in html, v
    assert "cap-hint" in html               # live param hint under "Add capability"
    assert 'data-act="caphelp"' in html     # click a capability verb to see what it means
    assert "cap-ref" in html                # a capabilities reference
    # adhesion "partner" is explained inline
    assert "partner:" in html


def test_run_has_editable_name_with_default():
    html = STATIC.read_text()
    assert 'id="run-name"' in html                       # an editable run-name field
    # the run label keeps the saved-runs filter prefix AND uses the name
    assert "startsWith(\"blueprint-studio\")" in html     # filter prefix preserved
    assert "run-name" in html and "blueprint-studio " in html


def test_compile_view_shows_initial_cohort_summary_and_caption():
    html = STATIC.read_text()
    # a cohort summary derived from the composite's config.initial_state
    assert "_cohortSummary" in html
    assert "cells placed" in html
    # a caption explaining where the initial state lives / how stores fill
    assert "config.initial_state" in html


def test_run_artifact_links_use_served_assets_base():
    html = STATIC.read_text()
    # overlay/video "View" links must target the served /assets/ path, not a bare
    # relative name (which resolves under /plugins/blueprint-studio/ -> 404).
    assert "${SPA}/assets/" in html
    # no bare-relative artifact hrefs remain
    assert "href:`${out}.html`" not in html
    assert "href:`_studio_runs/${out}.html`" not in html
    assert "artHref=`${esc(String(cfg.overlay_out))}.html`" not in html
    assert "artHref=`_studio_runs/${esc(String(cfg.video_out))}.html`" not in html


def test_studio_has_five_stage_spine_and_preserves_controls():
    html = STATIC.read_text()
    # five labeled stages
    for marker in ("stage-actors", "stage-assemble", "stage-compile", "stage-run", "stage-results"):
        assert marker in html, marker
    # the composite ("spec") viewer now lives in the compile stage and is the ONLY current-engine spec button
    assert html.count('id="spec-current-btn"') == 1
    # every engine survives the reorg, including tri + divergence
    for e in ("eng-cpm", "eng-vertex", "eng-munk", "eng-tri", "eng-divergence"):
        assert e in html, e
    # power controls still present: subcellular tiles, raw YAML, saved-run per-run spec
    assert 'id="subcells"' in html
    assert 'id="bp"' in html
    assert "_specForRun" in html


def test_studio_formal_framing_place_link_install():
    html = STATIC.read_text()
    # the spine is relabeled around the formal model: capabilities are open ports,
    # the actors are placed, then the ports are linked and processes installed.
    assert " Place <span" in html                 # stage 2 header renamed to Place
    assert "Link + install" in html               # stage 3 header renamed
    assert ">Place &#8595;" in html               # the actor "Place down" button (was "Compile down")
    assert "Link + install → executable composite" in html   # the composite button, reframed
    # the header pipeline flow bar
    assert 'class="flowbar"' in html
    # capabilities presented as declared-but-unwired open ports on every card
    assert "open port" in html
    assert "function portChips(" in html
    assert 'class="ports"' in html or "class=\\\"ports\\\"" in html


def test_studio_link_view_derived_and_fusion_annotated():
    html = STATIC.read_text()
    # a stage-3 link graph, derived client-side from the roster's capabilities
    assert 'id="link-view"' in html
    assert "function linkGraph(" in html
    assert "function renderLinkView(" in html
    # it is kept in sync with the roster (called from renderActors)
    assert "renderLinkView();" in html
    # each link group is annotated with the process it installs (the fusion story)
    assert "FieldProcess" in html and "RulesProcess" in html
    assert "irreducibly shared" in html            # the one mechanics substrate
    # the derivation covers the coupling verbs
    for verb in ("secretes", "consumes", "chemotaxis", "kills", "becomes", "recruited"):
        assert verb in html, verb
