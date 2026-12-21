"""What the caller hears from code (not from the model), per call language. Model-facing text (tool results,
prompt rules) stays in Portuguese: the prompt tells the model which language to speak.
"""

LANGS = ("pt", "en")


def lang_or_default(lang: str | None) -> str:
    return lang if lang in LANGS else "pt"


TEXT = {
    "pt": {
        "opening": ("Olá! Aqui é a assistente virtual da {company}. Sou uma inteligência artificial, "
                    "e esta conversa é transcrita para registro. Como posso te ajudar?"),
        "confirm_lead": ("Deixa eu confirmar: {name}, da empresa {company}, {email}, {phone}. "
                         "Se estiver tudo certo, responda só sim; se não, me diga o que corrigir."),
        "email": "e-mail {spelled}", "no_email": "sem e-mail",
        "phone_last4": "telefone terminado em {digits}", "phone": "telefone {digits}", "no_phone": "sem telefone",
        "email_words": {"@": "arroba", ".": "ponto", "-": "hífen", "_": "underline"},
        "confirm_meeting": ("Então fica a reunião {slot}, de {minutes} minutos com um vendedor. "
                            "Posso confirmar? Responda só sim ou não."),
        "closed": "No momento não estamos atendendo por aqui. Por favor, tente de novo amanhã.",
        "time_up": "Nosso tempo de ligação acabou. Um vendedor pode continuar com você. Obrigada e até mais!",
        "safe_line": "Desculpe, não consegui seguir com isso. Um vendedor vai te retornar em breve.",
        "hold_on": "Só um instante, vou anotar aqui e um vendedor te retorna.",
    },
    "en": {
        "opening": ("Hi! This is {company}'s virtual assistant. I'm an artificial intelligence, "
                    "and this call is transcribed for our records. How can I help you?"),
        "confirm_lead": ("Let me confirm: {name}, from {company}, {email}, {phone}. "
                         "If everything is right, just say yes; if not, tell me what to fix."),
        "email": "e-mail {spelled}", "no_email": "no e-mail",
        "phone_last4": "phone ending in {digits}", "phone": "phone {digits}", "no_phone": "no phone",
        "email_words": {"@": "at", ".": "dot", "-": "dash", "_": "underscore"},
        "confirm_meeting": ("So the meeting is {slot}, {minutes} minutes with a salesperson. "
                            "Shall I book it? Just say yes or no."),
        "closed": "We're not taking calls here right now. Please try again tomorrow.",
        "time_up": "We've reached the end of our call time. A salesperson can pick it up from here. Thanks, bye!",
        "safe_line": "Sorry, I couldn't go on with that. A salesperson will get back to you soon.",
        "hold_on": "Just a moment, I'm noting this down and a salesperson will get back to you.",
    },
}
