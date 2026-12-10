from collectors import (
    catho,
    guiaserra,
    gupy,
    infojobs,
    maisvagas,
    solides,
    superestagios,
    vagascom,
)

COLLECTORS = {
    "gupy": gupy.collect,
    "maisvagas": maisvagas.collect,
    "guiaserra": guiaserra.collect,
    "infojobs": infojobs.collect,
    "vagascom": vagascom.collect,
    "solides": solides.collect,
    "catho": catho.collect,
    "superestagios": superestagios.collect,
}
