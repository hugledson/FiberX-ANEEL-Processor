# FiberX Auditor ANEEL: padronização

## Problemas encontrados
1. `municipios.json` listava **todos** os municípios do IBGE da UF, com ou sem pacote.
2. Duas distribuidoras no mesmo município gravavam o mesmo `postes.json.gz`: uma
   apagava os postes da outra, ou a segunda era pulada como "já atualizada".
3. Falha ao listar o R2 era ignorada (`|| true`) e virava "não há nada publicado".
4. Não havia validação nem cópia de segurança antes de sobrescrever.
5. Workflows antigos ainda publicam GeoJSON no formato anterior.

## Arquivos
| Arquivo | Situação |
|---|---|
| `processar_municipios.py` | alterado: só deixou de gerar o índice |
| `lista_existentes.py` | reescrito: atualização conferida por distribuidora |
| `.github/workflows/processar_todos_estados.yml` | alterado |
| `.github/workflows/atualizar_indices_auditor.yml` | novo: só índices |
| `publicar_pacotes.py`, `pacotes_auditor.py`, `gerar_indices.py`, `r2.py` | novos |
| `tests/test_auditor.py` | novo |

## Como publicar
1. No GitHub, crie um branch (ex.: `padronizacao-auditor`) e envie os arquivos
   mantendo as pastas. Confira se a pasta `.github` foi junto.
2. **Antes de juntar ao `main`, confirme que o app lê de `AUDITOR/`.** Se ele ainda
   lê `UF/municipios.json`, os caminhos antigos continuam no R2, intactos.
3. Faça o merge. Em Actions, desative (menu "..." > Disable workflow) os antigos:
   - **Perigoso:** `processar.yml` (grava em `AUDITOR/PR/` no formato antigo).
   - `publicar_al/ba/ce/pb/pe/pi/rn_r2.yml`, `publicar_municipios_r2.yml`
   - `processar_<uf>.yml`, `processar_enel_sp.yml`, `processar_ceee_rs.yml`, `processar_rge.yml`
   - `consolidar_rs.yml`, `reconstruir_indices_r2.yml`, `reconstruir_municipios.yml`,
     `reconstruir_municipios_ce.yml`
4. Rode **Atualizar indices** com `simular` marcado e confira as contagens por UF.
5. Teste **uma** distribuidora e **um** município no workflow principal
   (campos `distribuidoras` e `municipio`). Baixe o pacote e confira no app.
6. Só então rode mais distribuidoras. `TODOS` processa o Brasil inteiro.

## Recuperação
As versões substituídas ficam em `AUDITOR_BACKUP/`. Para restaurar, copie o objeto
de volta para o caminho original e rode "Atualizar indices". Nada é apagado
automaticamente, então essa pasta cresce e ocupa espaço no R2.

## Contrato para o app
- `AUDITOR/<UF>/municipios.json`: `uf`, `total_municipios` e `arquivos[]` com
  `municipio`, `nome`, `arquivo`, `bytes`, `atualizado_em`, `hash`.
- Guarde o `hash` junto do pacote local. Baixe de novo só se ele mudar.
  Sem internet, use o pacote salvo.
- O pacote é GZIP sem `Content-Encoding`: o app precisa descompactar.
- Só substitua o pacote local depois de baixar, descompactar e interpretar o novo.
- Com duas distribuidoras, o pacote ganha `fontes[]`, e um `COD_ID` repetido
  vira a chave `COD_ID@DIST`. A busca por código deve olhar `poste.COD_ID`.

## Dados em `dados/`
Têm só os postes, sem redes nem equipamentos. Não foram convertidos, porque o pacote
ficaria incompleto. Essas UFs precisam ser processadas pelo workflow principal.
