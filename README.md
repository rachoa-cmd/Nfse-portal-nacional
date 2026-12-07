# NFS-e Nacional — sistema web de emissão

Sistema web simples para emitir NFS-e pelo **Sistema Nacional NFS-e** (API Sefin Nacional) a partir de uma
DPS (Declaração de Prestação de Serviço) no **leiaute 1.01**, assinada com o certificado A1 do prestador.

Fluxo: tela → validação local → reserva do nº da DPS → XML da DPS → assinatura XMLDSig →
GZip + Base64 → `POST /nfse` com TLS mútuo → grava a chave de acesso e o XML da NFS-e autorizada.

## Instalação

Requer Python 3.10 ou superior.

**Windows (uso local por uma pessoa):** extraia o zip em `C:\NFSe`, rode `instalar.bat` uma vez e depois
use o atalho "NFS-e Nacional" na área de trabalho (`iniciar.bat`). O passo a passo para o usuário está em
`LEIA-ME - Instalacao no Windows.txt`. O `iniciar.py` sobe o sistema com waitress só em `127.0.0.1`,
abre o navegador e faz um backup diário automático em `backups/`, mantendo os 30 mais recentes. Para um
backup manual, use `backup.bat`. Se existir `certificados-ca.pem` na pasta, ele é usado como
`NFSE_CA_BUNDLE`.

**Servidor na nuvem (Ubuntu 24.04, ex.: AWS Lightsail):** com o endereço (ex.: DuckDNS) apontando para o
IP do servidor e as portas 80/443 liberadas, rode no terminal do servidor:

```bash
curl -fsSL https://raw.githubusercontent.com/rachoa-cmd/Nfse-portal-nacional/main/deploy/instalar-servidor.sh | sudo bash -s -- SEU-ENDERECO.duckdns.org
```

Sem digitação (funciona no terminal do navegador, inclusive pelo celular): o usuário é `admin` e a
senha é gerada e exibida no fim. Também dá para passar os dois: `... -- ENDERECO USUARIO SENHA`.
Depois de entrar, cadastre as demais pessoas na aba **Usuários** (cada uma com a própria senha). Para trocar a senha de recuperação: `sudo bash /opt/nfse/deploy/trocar-senha.sh NOVA-SENHA`. O servidor verifica o GitHub a cada 15 minutos e se atualiza sozinho (com backup antes e volta automática se a nova versão não subir). Em seguida, o script:
- atualiza o Ubuntu e ativa as atualizações automáticas de segurança;
- testa a conexão com a Sefin;
- instala o sistema em `/opt/nfse`, com os dados em `/var/lib/nfse`;
- cria o serviço `nfse` (waitress em 127.0.0.1:5000);
- configura o Caddy com HTTPS automático;
- agenda o backup diário às 02:30, em `/opt/nfse/backups`.

Para atualizar a versão depois: `sudo bash /opt/nfse/deploy/atualizar.sh`.

Outros sistemas:

```bash
pip install -r requirements.txt      # flask, lxml, cryptography, waitress
python app.py                         # http://localhost:5000
```

Variáveis de ambiente opcionais:

| Variável | Uso |
|---|---|
| `NFSE_USUARIO` / `NFSE_SENHA` | Cria o primeiro administrador na primeira execução e continua valendo como acesso de recuperação |
| `NFSE_COOKIE_SEGURO` | `1` = cookie de sessão só por HTTPS (o instalador do servidor já define) |
| `NFSE_HOST` / `NFSE_PORTA` | Endereço e porta (padrão `127.0.0.1:5000`) |
| `NFSE_DATA_DIR` | Pasta do banco SQLite e do certificado (padrão `./data`) |
| `NFSE_CA_BUNDLE` | Arquivo PEM com as CAs para validar o TLS da Sefin, se o seu sistema não confiar na cadeia do servidor |
| `NFSE_TIMEOUT` | Timeout da API em segundos (padrão 60) |

**Validação pelo XSD (recomendado):** baixe o pacote de esquemas XSD v1.01 na documentação técnica do
portal (gov.br/nfse → Documentação técnica → Esquemas XSD) e copie `DPS_v1.01.xsd`,
`tiposComplexos_v1.01.xsd`, `tiposSimples_v1.01.xsd` e `xmldsig-core-schema.xsd` para `./schemas`.
Com os arquivos lá, toda DPS é validada antes do envio, e a prévia mostra "XSD: validado".

## Primeiro uso

1. **Parâmetros → Certificado**: envie o `.pfx` (e-CNPJ A1) e a senha. O CNPJ do titular é preenchido
   automaticamente.
2. **Parâmetros**: município emissor (IBGE), situação no Simples, alíquota, código de tributação nacional,
   NBS e descrição padrão. Comece em **Produção restrita** (padrão).
3. **Clientes**: cadastre nome/razão social, CPF/CNPJ e o valor da nota de cada cliente.
4. **Emitir**: escolha o cliente. Nome, documento, valor, alíquota, código do ISS e descrição já vêm
   preenchidos e a data de emissão fica travada no dia. Use **Pré-visualizar XML** para ver a DPS
   assinada sem transmitir.

## Filhos no cadastro de clientes (escolas)

Em **Parâmetros**, informe o **CNAE principal** do prestador. Se ele começar com 8511 (educação
infantil, creche), 8512 (educação infantil, pré-escola) ou 8513 (ensino fundamental), o cadastro de
clientes passa a ter a lista de **filhos (alunos)**, até 20 por cliente.

- A busca em **Clientes** e em **Emitir** encontra o responsável pelo nome do filho, além de nome e
  CPF/CNPJ. Acentos e maiúsculas não importam.
- Os nomes ficam só no banco local (tabela `cliente_filhos`) e **não** vão para o XML da nota.
- Se o CNAE mudar para outra atividade, os campos somem, mas os nomes gravados continuam no banco.
- São dados pessoais de crianças. Pela LGPD (art. 14), trate-os só para essa finalidade e restrinja o
  acesso ao sistema.

## Campos pedidos × XML da DPS

| Campo na tela | Origem do valor | Tag no XML |
|---|---|---|
| Nome/Razão social do cliente | Cadastro de clientes | `toma/xNome` |
| CPF/CNPJ do cliente | Cadastro de clientes (validado mód. 11, aceita CNPJ alfanumérico) | `toma/CPF` ou `toma/CNPJ` |
| Alíquota do ISS | Parâmetro (pré-preenchido) | `tribMun/pAliq`, **só quando o leiaute exige** (ver abaixo) |
| Código de ISS | Parâmetro (pré-preenchido) | `cServ/cTribNac` (6 dígitos: item, subitem e desdobro da LC 116) |
| Valor da nota | Cadastro do cliente (editável na nota) | `vServPrest/vServ` |
| Data de emissão | Data do dia, travada | `dhEmi` e `dCompet` |

O leiaute também exige estes campos, que ficam nos parâmetros ou são automáticos:

- **Descrição do serviço** (`xDescServ`), obrigatória: padrão nos parâmetros, ou por cliente.
- **Prestador**: CNPJ/CPF, regime (`opSimpNac`, `regApTribSN`, `regEspTrib`) e IM (opcional). Nome e
  endereço do prestador **não** são enviados quando ele mesmo emite (rejeições E0121/E0128); a Sefin
  usa o cadastro.
- **Local da prestação** (`cLocPrestacao`), igual ao município emissor por padrão.
- **Série e número da DPS**: série 900 por padrão. Aplicativo próprio usa a faixa 00001–49999 (E0010).
  A numeração é sequencial e controlada pelo sistema.
- **Id da DPS**: `DPS` + município(7) + tipo de inscrição(1) + CNPJ/CPF(14) + série(5) + nDPS(15).
- **Tributação**: `tribISSQN`, `tpRetISSQN` e `totTrib` (`indTotTrib=0`, ou `pTotTribSN` para ME/EPP
  quando informado).
- **NBS** (`cNBS`): opcional no XSD 1.01, mas convém preencher, porque a reforma tributária passa a usá-lo.

### Quando a alíquota vai no XML (`pAliq`)

No Sistema Nacional, quando o município de incidência é conveniado, a alíquota vem da parametrização do
município, e informá-la causa rejeição. Por isso, no modo **Automático**, o sistema envia `pAliq` apenas
quando o leiaute exige:

| Situação | `pAliq` |
|---|---|
| MEI, imunidade/exportação/não incidência ou regime especial | nunca (E0600 e outras) |
| Não optante, município conveniado | não envia (E0617) |
| Não optante, município **não** conveniado | envia |
| ME/EPP com ISS pelo Simples (`regApTribSN=1`) **com** retenção | envia (E0621) |
| ME/EPP com ISS pelo Simples **sem** retenção | não envia (E0625) |
| ME/EPP com ISS fora do Simples (`regApTribSN=2/3`) | envia só se o município não for conveniado |

Alíquota acima de 5% é recusada localmente (E0595). Se precisar, use os modos "Sempre" ou "Nunca" nos
parâmetros. Mesmo quando não vai no XML, a alíquota serve para mostrar o ISS estimado na tela.

## Assinatura e transmissão

- XMLDSig enveloped, referência `#Id` de `infDPS`, C14N inclusiva, transformações enveloped + C14N,
  **RSA-SHA1** (padrão) ou RSA-SHA256, `KeyInfo` só com o certificado, sem prefixo `ds:` (E1228).
- Endpoints usados (é possível sobrescrever a URL nos parâmetros):
  - Produção: `https://sefin.nfse.gov.br/SefinNacional`
  - Produção restrita: `https://sefin.producaorestrita.nfse.gov.br/SefinNacional`
  - `POST /nfse` com `{"dpsXmlGZipB64": ...}` · `GET /dps/{id}` · `GET /nfse/{chave}`
- **Reenvio seguro**: em falha de comunicação ou rejeição, o botão *Reenviar* consulta primeiro
  `GET /dps/{id}`. Se a NFS-e já tiver sido gerada (resposta perdida), ela só é recuperada, sem emitir
  de novo. Se a rejeição foi por número duplicado (E0014), um novo nDPS é reservado.
- O `dhEmi` é gerado 60 s antes do horário local, para evitar rejeição por data posterior ao
  processamento.

## Testes

```bash
python -m tests.test_fluxo
```

O teste sobe uma Sefin simulada com TLS mútuo e usa um certificado autoassinado. Ele cobre cadastro,
prévia, emissão autorizada, rejeição E0014 com reenvio e as regras de `pAliq` em três regimes. A
assinatura gerada também foi verificada com a implementação XMLDSig do Java (SHA-1 e SHA-256), e o
XML, validado contra o XSD 1.01.

## Fora do escopo desta versão

- Cancelamento e substituição de NFS-e (eventos)
- DANFSe em PDF
- Grupo IBS/CBS (opcional no leiaute 1.01). A homologação já aplica o leiaute novo da NT 009 (schema
  1.02), então acompanhe as notas técnicas antes de ele valer em produção.
- Endereço do tomador, intermediário, deduções, obra e evento

## Arquivos

```
app.py               rotas HTTP (Flask) e API JSON
iniciar.py / *.bat   inicialização local no Windows, instalador e backup
backup.py            backup da pasta data/ (SQLite via API de backup)
deploy/              instalação e atualização em servidor Ubuntu (systemd + Caddy)
nfse/dps.py          montagem do XML da DPS, regras de pAliq, validação local e XSD
nfse/assinatura.py   XMLDSig
nfse/sefin.py        cliente da API Sefin Nacional (mTLS, gzip+base64)
nfse/emissao.py      fluxo de emissão, numeração e reenvio
nfse/certificado.py  leitura do A1 (.pfx)
nfse/db.py           SQLite (clientes, filhos, parâmetros, notas)
static/              interface web (logo em static/logo.png, cores no início de static/style.css)
```

> A senha do certificado fica no banco local (`data/nfse.db`). Proteja a pasta `data/`, cadastre usuários
> (ou defina `NFSE_USUARIO`/`NFSE_SENHA`) e não exponha o sistema na internet sem HTTPS na frente.

## Usuários e permissões

- **Sem nenhum usuário** (uso local em um único computador): o sistema abre direto, sem login.
- Ao cadastrar o primeiro usuário (aba **Usuários**) ou definir `NFSE_USUARIO`, o login passa a ser exigido.
- Perfis: **Administrador** (tudo: parâmetros, certificado, usuários) e **Emissor** (emite notas, consulta notas e cadastra clientes).
- Cada nota registra quem a emitiu (coluna "Emitida por"). Usuário que já emitiu notas é inativado em vez de excluído.
- Senhas guardadas com hash; mínimo de 8 caracteres; cada um troca a sua em *menu do usuário → Trocar minha senha*.
  Trocar a senha encerra as outras sessões daquele usuário. Sessão expira em 12 horas.
- Proteções: bloqueio de 15 min após 8 tentativas erradas por IP; sempre resta ao menos um administrador ativo;
  alterações só aceitas em JSON (evita envio forjado a partir de outro site).

## Sites estáticos no mesmo servidor

A pasta `sites/` guarda sites simples (HTML) publicados pelo mesmo servidor, com HTTPS automático.
`sites/sites.conf` diz onde cada um aparece:

```
# criativo  /site                       # opcional: https://<endereço do sistema>/site/
criativo  escolacriativo.duckdns.org    # endereço próprio (precisa apontar para o IP do servidor)
```

O `deploy/configurar-sites.sh` gera a configuração do Caddy a partir desse arquivo e só recarrega o
Caddy quando algo muda. Ele roda a cada atualização automática (15 min), então basta publicar no GitHub.
