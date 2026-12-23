import copy

from veilgate.pseudonymize import (
    Mapping,
    binary_blocks,
    pseudonymize_request,
    restore_response,
)

EMAIL = "camille.roux@exemple.fr"
NAME = "Camille Roux"


def test_tokens_follow_first_appearance(detector):
    body = {"messages": [{"role": "user", "content": f"Écris à {NAME} ({EMAIL})."}]}
    m = pseudonymize_request(body, detector)
    assert body["messages"][0]["content"] == "Écris à <PERSON_1> (<EMAIL_1>)."
    assert m.to_value == {"<PERSON_1>": NAME, "<EMAIL_1>": EMAIL}


def test_stable_tokens_across_turns(detector):
    turn1 = {"messages": [{"role": "user", "content": f"Le client {NAME} a écrit."}]}
    pseudonymize_request(turn1, detector)
    turn2 = {
        "messages": [
            {"role": "user", "content": f"Le client {NAME} a écrit."},
            {"role": "assistant", "content": f"Que voulez-vous répondre à {NAME} ?"},
            {"role": "user", "content": f"Réponds à {EMAIL}, en copie Paul Girard."},
        ]
    }
    pseudonymize_request(turn2, detector)
    # The first message is byte-identical on both turns: upstream prompt caching still works.
    assert turn2["messages"][0]["content"] == turn1["messages"][0]["content"]
    assert "<PERSON_1>" in turn2["messages"][1]["content"]
    assert turn2["messages"][2]["content"] == "Réponds à <EMAIL_1>, en copie <PERSON_2>."


def test_value_masked_everywhere_even_where_detection_misses(detector):
    # "Roux" alone in a list is not something NER would flag; the full name elsewhere is.
    body = {
        "messages": [
            {"role": "user", "content": f"Contact : {NAME}."},
            {"role": "user", "content": f"liste: {NAME}; x; y"},
        ]
    }
    pseudonymize_request(body, detector)
    assert NAME not in str(body)


def test_tool_use_and_results_are_masked(detector):
    body = {
        "system": [{"type": "text", "text": f"Assistant de {NAME}."}],
        "messages": [
            {"role": "user", "content": "Envoie le mail."},
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "send_mail",
                        "input": {"to": [EMAIL], "body": f"Bonjour {NAME}"},
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "t1",
                        "content": [{"type": "text", "text": f"Envoyé à {EMAIL}"}],
                    }
                ],
            },
        ],
    }
    pseudonymize_request(body, detector)
    assert EMAIL not in str(body) and NAME not in str(body)
    assert body["messages"][1]["content"][0]["input"]["to"] == ["<EMAIL_1>"]


def test_thinking_blocks_are_untouched(detector):
    block = {"type": "thinking", "thinking": f"{NAME} wants a reply", "signature": "sig"}
    body = {"messages": [{"role": "assistant", "content": [copy.deepcopy(block)]}]}
    pseudonymize_request(body, detector)
    assert body["messages"][0]["content"][0] == block


def test_binary_blocks_are_counted():
    body = {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {}},
                    {"type": "tool_result", "content": [{"type": "document", "source": {}}]},
                ],
            }
        ]
    }
    assert binary_blocks(body) == 2


def test_restore_response_text_and_tool_input():
    m = Mapping()
    m.add(NAME, "PERSON")
    m.add(EMAIL, "EMAIL_ADDRESS")
    resp = {
        "content": [
            {"type": "text", "text": "Voici le mail pour <PERSON_1>."},
            {"type": "tool_use", "input": {"to": "<EMAIL_1>", "cc": ["<PERSON_7>"]}},
        ]
    }
    restore_response(resp, m)
    assert resp["content"][0]["text"] == f"Voici le mail pour {NAME}."
    assert resp["content"][1]["input"] == {"to": EMAIL, "cc": ["<PERSON_7>"]}


def test_restore_tolerates_how_models_write_tokens():
    m = Mapping()
    m.add(NAME, "PERSON")
    assert m.restore("<Person_1>, <person_1>") == f"{NAME}, {NAME}"
    # Bare forms are identifiers in generated code, never tokens.
    assert m.restore("PERSON_1 = x; person_1.name") == "PERSON_1 = x; person_1.name"
