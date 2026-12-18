import json
import re
from html import unescape
from sqlalchemy import select
from sqlalchemy.orm import Session
from lift_annotations.models import Assignment, ReviewItem

def boot(page):
    return json.loads(re.search(r'<script id="review-data" type="application/json">(.*?)</script>',page.text,re.S).group(1))

def test_public_homepage_shows_symbolic_reasoning_application(client):
    response = client.get("/entaillab")
    assert response.status_code == 200
    for target in (
        "<title>EntailLab</title>", "<h1>EntailLab</h1>", "EntailLab in DeonticBench",
        'href="/login"', "tree/main/annotation_platform", "uscis_aao_annotations.zip",
        'href="#applications"', 'id="applications"', "Application to symbolic reasoning",
        "<code>claimed_earlier_filing_day(425).</code>", "The petitioner claimed there was an earlier filing",
    ):
        assert target in response.text
    for image in ("aao-review-workspace.png", "aao-linked-contradiction.png"):
        path = "/static/research/" + image
        assert path in response.text
        assert client.get(path).mimetype == "image/png"
    assert "review-data" not in response.text
    assert "Research materials" not in response.text
    for removed_link in ("uscis_aao_annotations.json", "facts_stage1_extraction_prompt.txt",
                         "facts_stage2_verification_prompt.txt", "label-leakage.md"):
        assert removed_link not in response.text

def test_documents_and_workspace_are_private(app, client, login, assignment_id):
    assert client.get('/documents').status_code==302
    assert "<title>Sign in · EntailLab</title>" in client.get("/login").text
    login()
    assert client.get("/workspace").location.endswith("/documents")
    assert '<title>Your documents · EntailLab</title>' in client.get('/documents').text
    page=client.get('/review/'+assignment_id)
    assert page.status_code==200
    assert '<title>Test item · EntailLab</title>' in page.text
    data=boot(page)
    assert data['source']==app.config['FIXTURE_IDS']['source']
    assert data['representation']==app.config['FIXTURE_IDS']['representation']
    other=app.config['FIXTURE_IDS']['assignments']['other']
    assert client.get('/review/'+other).status_code==404

def test_annotation_macro_preserves_the_exact_displayed_text(app, client, login, assignment_id):
    login()
    page = client.get('/review/' + assignment_id)
    for side in ('source', 'representation'):
        match = re.search(r'id="' + side + r'-text"[^>]*>(.*?)</div>', page.text, re.S)
        assert match is not None
        assert unescape(match.group(1)) == app.config['FIXTURE_IDS'][side]

def test_next_item_and_unfinished_navigation_cross_documents(app, client, login, assignment_id):
    runner=app.test_cli_runner()
    assert runner.invoke(args=['seed-demo','--annotator','reviewer']).exit_code==0
    login()
    data=boot(client.get('/review/'+assignment_id))
    assert data['next_url'].startswith('/review/')
    assert data['unfinished_url'].startswith('/review/')
    assert data['previous_url'].startswith('/review/')
    assert 'Returning from the Red Zone' in client.get(data['next_url']).text

def test_script_like_text_is_rendered_as_data_not_markup(app, client, login, assignment_id):
    with Session(app.extensions['annotation_engine']) as session:
        item=session.get(ReviewItem,app.config['FIXTURE_IDS']['item'])
        item.source_text='</script><script>alert("unsafe")</script>'
        session.commit()
    login()
    page=client.get('/review/'+assignment_id)
    assert '<script>alert("unsafe")</script>' not in page.text
    assert boot(page)['source']=='</script><script>alert("unsafe")</script>'

def test_submitted_page_is_read_only(client, login, assignment_id, payload):
    import uuid
    token=login()
    payload.update(rating=5,submission_token=str(uuid.uuid4()))
    assert client.post('/api/assignments/'+assignment_id+'/submit',json=payload,headers={'X-CSRFToken':token}).status_code==200
    data=boot(client.get('/review/'+assignment_id))
    assert data['review']['submitted'] is True

def test_documented_private_account_setup_can_sign_in_and_receive_demo_items(app, client, login):
    password = 'Local-checkpoint-test-123'
    runner = app.test_cli_runner()
    result = runner.invoke(args=['create-user', '--username', 'newreviewer', '--role', 'annotator'],
                           input=password+'\n'+password+'\n')
    assert result.exit_code == 0, result.output
    assert runner.invoke(args=['seed-demo', '--annotator', 'newreviewer']).exit_code == 0
    assert login(username='newreviewer', password=password)
    page = client.get('/documents')
    assert page.status_code == 200
    assert 'Flight safety' in page.text and 'Course operations' in page.text
