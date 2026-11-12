# Controle de Vencimentos de Contratos — SEPLAN-TO

Sistema multiusuário para acompanhar vencimentos, termos aditivos, pagamentos e publicações do Diário Oficial
dos contratos da Secretaria do Planejamento e Orçamento do Tocantins.

Desenvolvido por Moisés de Castro — SEPLAN-TO.

O uso do dia a dia está no [manual do usuário](docs/MANUAL-USUARIO.md). Este documento trata de instalação,
configuração, backup e atualização.

## Sumário

1. [Rodar em um computador de testes (Windows)](#1-rodar-em-um-computador-de-testes-windows)
2. [Preparar o computador servidor](#2-preparar-o-computador-servidor)
3. [Instalar com Docker (recomendado)](#3-instalar-com-docker-recomendado)
4. [Instalar sem Docker](#4-instalar-sem-docker)
5. [Criar o primeiro administrador](#5-criar-o-primeiro-administrador)
6. [Configuração](#6-configuração)
7. [Backup e restauração](#7-backup-e-restauração)
8. [Atualizar o sistema](#8-atualizar-o-sistema)
9. [Dados de exemplo](#9-dados-de-exemplo)
10. [Testes automatizados](#10-testes-automatizados)
11. [Segurança e LGPD](#11-segurança-e-lgpd)
12. [Organização do código](#12-organização-do-código)

## 1. Rodar em um computador de testes (Windows)

Requisitos: Python 3.12 e PostgreSQL.

```powershell
python -m venv "$env:LOCALAPPDATA\seplan-contratos\venv"
& "$env:LOCALAPPDATA\seplan-contratos\venv\Scripts\pip.exe" install -r requirements.txt
```

Crie um banco e um usuário no PostgreSQL, copie `.env.example` para `.env` e preencha, usando `DEBUG=True`,
`USAR_HTTPS=False` e `CONFIAR_PROXY=False`. O ambiente virtual fica fora da pasta do projeto para não ser
sincronizado pelo OneDrive.

Depois, dê dois cliques em `scripts\rodar-local.bat`. O sistema abre em http://127.0.0.1:8000/; feche a janela
preta para parar.

## 2. Preparar o computador servidor

Recomendação: **Ubuntu Server 24.04 LTS**, 64 bits, pelo menos 4 GB de memória e, de preferência, SSD.

- **Autorização da rede:** confirme com a TI que o computador pode ficar ligado à rede da Secretaria.
- **IP fixo:** o endereço do servidor não pode mudar, ou os usuários perdem o acesso.
- **Nobreak:** evita corromper o banco em quedas de energia.
- **Segundo disco ou outra máquina para o backup:** um disco antigo pode falhar e levar os dados junto
  ([seção 7](#7-backup-e-restauração)).
- **Firewall:** libere só as portas 80 e 443 para a rede interna. Não publique o sistema na internet.

## 3. Instalar com Docker (recomendado)

Instale o [Docker Engine com o plugin Compose](https://docs.docker.com/engine/install/ubuntu/) e copie o projeto
para `/opt/contratos`.

```sh
cd /opt/contratos
cp .env.example .env
chmod 600 .env                               # só o dono lê o arquivo de segredos
nano .env                                    # veja a seção 6
sh deploy/gerar-certificado.sh 192.168.0.10  # use o IP ou o nome do servidor
docker compose up -d --build
```

Acesse `https://192.168.0.10`. O navegador mostra um alerta porque o certificado é próprio. Para eliminá-lo,
instale `deploy/certs/servidor.crt` como autoridade confiável em cada computador (no Windows: abrir o arquivo >
Instalar Certificado > "Autoridades de Certificação Raiz Confiáveis"). Se a TI puder emitir um certificado,
substitua `servidor.crt` e `servidor.key` por ele e reinicie o Nginx (`docker compose restart nginx`).

O `docker compose` sobe quatro serviços: `db` (PostgreSQL), `app` (o sistema), `agendador` (resumo diário e
limpeza de sessões) e `nginx` (HTTPS). Todos voltam sozinhos quando o computador reinicia.

Comandos úteis:

```sh
docker compose ps                  # situação dos serviços
docker compose logs -f app         # registros do sistema
docker compose exec app python manage.py criar_admin
```

## 4. Instalar sem Docker

Em Ubuntu Server, como administrador:

```sh
sudo apt install python3.12 python3.12-venv postgresql nginx
sudo useradd --system --home /opt/contratos contratos
sudo -u postgres createuser --pwprompt contratos
sudo -u postgres createdb --owner contratos contratos

# Copie o projeto para /opt/contratos e depois:
cd /opt/contratos
sudo python3.12 -m venv venv
sudo venv/bin/pip install -r requirements.txt
sudo cp .env.example .env && sudo nano .env   # preencha DATABASE_URL e ARQUIVOS_ROOT=/opt/contratos/dados
sudo mkdir -p dados staticfiles
sudo chown -R contratos:contratos /opt/contratos
sudo chmod 600 .env
sudo -u contratos venv/bin/python manage.py migrate
sudo -u contratos venv/bin/python manage.py collectstatic --noinput

sudo cp deploy/contratos.service /etc/systemd/system/
sudo systemctl enable --now contratos

sudo sh deploy/gerar-certificado.sh 192.168.0.10
sudo mkdir -p /etc/nginx/certs && sudo cp deploy/certs/* /etc/nginx/certs/
sudo cp deploy/nginx-sem-docker.conf /etc/nginx/sites-available/contratos
sudo ln -s /etc/nginx/sites-available/contratos /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo systemctl reload nginx
```

Tarefas diárias (`sudo crontab -u contratos -e`):

```cron
0 7 * * *  cd /opt/contratos && venv/bin/python manage.py enviar_resumo_diario
15 7 * * * cd /opt/contratos && venv/bin/python manage.py clearsessions
```

Backup sem Docker (`sudo crontab -e`), ajustando o destino para outro disco:

```cron
0 22 * * * sudo -u postgres pg_dump contratos | gzip > /mnt/backup/banco-$(date +\%F).sql.gz
5 22 * * * tar -czf /mnt/backup/arquivos-$(date +\%F).tar.gz -C /opt/contratos dados
```

## 5. Criar o primeiro administrador

Há duas opções. O sistema nunca fica aberto para qualquer pessoa se tornar administrador.

1. **Por comando no servidor (recomendado).** Pede usuário, nome, e-mail e senha. Também serve para criar outro
   administrador se o acesso se perder.

   ```sh
   docker compose exec app python manage.py criar_admin       # com Docker
   venv/bin/python manage.py criar_admin                      # sem Docker
   ```

2. **Pela tela "Primeiro acesso".** Só funciona se `CODIGO_INSTALACAO` estiver definido no `.env`, pois a tela
   exige esse código. Ela só existe enquanto não há nenhum administrador e fecha de vez depois do primeiro. Com o
   código vazio, a tela apenas orienta o uso do comando.

Para recuperar a senha de um administrador: `python manage.py changepassword LOGIN`.

## 6. Configuração

Tudo fica no `.env`, documentado em [`.env.example`](.env.example). O mínimo para produção:

| Variável | Valor |
|---|---|
| `DEBUG` | `False` |
| `SECRET_KEY` | gere com o comando indicado no `.env.example` |
| `ALLOWED_HOSTS` | IP ou nome do servidor, ex.: `192.168.0.10` |
| `CSRF_TRUSTED_ORIGINS` | ex.: `https://192.168.0.10` |
| `POSTGRES_PASSWORD` | senha forte, só letras e números (com Docker) |
| `DATABASE_URL`, `ARQUIVOS_ROOT` | só na instalação sem Docker |
| `EMAIL_HOST` e demais `EMAIL_*` | só quando houver servidor de e-mail; vazio desliga os e-mails |
| `URL_SISTEMA` | endereço usado nos links dos e-mails |

Depois de alterar o `.env`, reinicie: `docker compose up -d` ou `sudo systemctl restart contratos`.

Os prazos de alerta, o limite de acréscimo e os dias dos lembretes são ajustados pelo administrador na tela
**Configurações**.

**E-mails:** sem servidor de e-mail, os avisos ficam só dentro do sistema. Para testar o envio:
`python manage.py enviar_resumo_diario --forcar`.

**Login corporativo (LDAP/Active Directory):** não está ativo, pois não foi identificado um serviço na Secretaria.
Se existir no futuro, o login é centralizado em `contas/servicos.py` (`verificar_credenciais`), mantendo a
autorização do administrador.

## 7. Backup e restauração

O backup precisa cobrir **o banco e os arquivos do Diário Oficial**, e deve ir para **outro disco ou outra
máquina**. Backup no mesmo disco não protege contra falha do disco.

```sh
sh scripts/backup.sh /mnt/backup
```

Agendamento diário às 22h, mantendo os últimos 30 dias (`crontab -e`):

```cron
0 22 * * * cd /opt/contratos && sh scripts/backup.sh /mnt/backup >> /var/log/contratos-backup.log 2>&1
```

Para restaurar (apaga os dados atuais, depois de pedir confirmação):

```sh
sh scripts/restaurar.sh /mnt/backup/banco-AAAA-MM-DD_HHMM.sql.gz /mnt/backup/arquivos-AAAA-MM-DD_HHMM.tar.gz
```

### Backup criptografado (recomendado quando o backup sai do servidor)

Se o backup for para outra máquina ou mídia removível, criptografe-o. Gere um arquivo com uma senha forte,
legível só pelo dono, e aponte `BACKUP_SENHA_ARQUIVO` para ele. A senha **nunca** vai na linha de comando nem no
cron — só no arquivo.

```sh
umask 077                                        # garante a permissão 600 do arquivo criado abaixo
mkdir -p /etc/contratos
python3 -c "import secrets; print(secrets.token_urlsafe(32))" > /etc/contratos/backup.senha
chmod 600 /etc/contratos/backup.senha            # só o dono lê a senha
```

Com a variável definida, os arquivos saem como `.sql.gz.gpg` e `.tar.gz.gpg` (GPG simétrico, AES256). Sem ela, o
backup continua em `.sql.gz` e `.tar.gz`. Agendamento no cron:

```cron
0 22 * * * cd /opt/contratos && BACKUP_SENHA_ARQUIVO=/etc/contratos/backup.senha sh scripts/backup.sh /mnt/backup >> /var/log/contratos-backup.log 2>&1
```

Para restaurar um backup criptografado, use a **mesma** senha:

```sh
BACKUP_SENHA_ARQUIVO=/etc/contratos/backup.senha sh scripts/restaurar.sh \
    /mnt/backup/banco-AAAA-MM-DD_HHMM.sql.gz.gpg /mnt/backup/arquivos-AAAA-MM-DD_HHMM.tar.gz.gpg
```

**Sem essa senha o backup não pode ser restaurado.** Guarde o arquivo `backup.senha` em local seguro e separado do
backup (por exemplo, em um gerenciador de senhas): perder a senha é perder o backup.

Guarde também o `.env` em local seguro: sem a `SECRET_KEY` e as senhas, a restauração fica mais trabalhosa. Faça um
teste de restauração em outra máquina depois de instalar: backup que nunca foi restaurado não é garantia.

As planilhas exportadas em **Configurações > Dados** ajudam na conferência, mas não substituem o backup.

## 8. Atualizar o sistema

Faça um backup antes. Depois, copie a nova versão do projeto, sem apagar o `.env` nem `deploy/certs`, e:

```sh
# Com Docker: as migrações do banco rodam sozinhas ao iniciar.
docker compose up -d --build

# Sem Docker:
sudo venv/bin/pip install -r requirements.txt
sudo -u contratos venv/bin/python manage.py migrate
sudo -u contratos venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart contratos
```

### Rotina de atualização (mensal)

Uma vez por mês, com um backup recente em mãos ([seção 7](#7-backup-e-restauração)):

1. **Faça o backup antes** de qualquer alteração.
2. **Atualize o Ubuntu:** `sudo apt update && sudo apt upgrade`.
3. **Atualize o Django dentro da série 5.2.x** em `requirements.txt` (ex.: `Django==5.2.z`, a última correção da
   série 5.2). Não pule para 5.3 ou 6.x sem testar com calma — a série 5.2 recebe correções de segurança.
4. **Rode os testes:** `python manage.py test`.
5. **Recrie os contêineres:** `docker compose pull && docker compose up -d --build`.

## 9. Dados de exemplo

Opcional, para demonstração: carrega os 12 processos fictícios do protótipo, com datas relativas ao dia de hoje.
O comando recusa rodar se já houver processos.

```sh
python manage.py carregar_exemplo
```

Os processos de exemplo não têm gestor com conta nem usuário responsável, então só administradores podem editá-los.

## 10. Testes automatizados

```sh
python manage.py test
```

Usam um banco temporário no PostgreSQL; o usuário do banco precisa da permissão `CREATEDB`.

## 11. Segurança e LGPD

- Senhas com Argon2; bloqueio de 15 minutos após 5 erros, por usuário + IP.
- Rate-limiting no Nginx por IP (camada extra contra flood): limite mais apertado nas telas de acesso
  (que fazem hashing Argon2) e um limite de conexões simultâneas. Ajuste as taxas em `deploy/nginx.conf`
  (ou `deploy/nginx-sem-docker.conf`) se a rede tiver muitos usuários atrás de um mesmo IP.
- Cookies protegidos (HttpOnly, Secure, SameSite) e proteção CSRF em todos os formulários.
- Sessão: sem "Manter conectado", termina ao fechar o navegador ou após 2 horas parada. Com a opção marcada, dura
  12 horas (ajustável por `SESSAO_MANTER_CONECTADO_HORAS` no `.env`).
- Toda página exige login, e as permissões são conferidas no servidor em cada ação.
- Upload só de PDF, JPG e PNG, até 20 MB, com verificação do conteúdo real e nome aleatório no disco. Os arquivos
  ficam fora da área pública e só são entregues a quem está logado.
- Nenhum segredo no código: tudo vem do `.env`, que não vai para o controle de versão. Em produção, deixe o `.env`
  com permissão 600 (`chmod 600 .env`).
- Backup (banco e arquivos do Diário Oficial) com retenção de 30 dias e criptografia opcional (GPG simétrico,
  AES256) para quando o backup sai do servidor ([seção 7](#7-backup-e-restauração)).
- **Dados pessoais coletados:** só os necessários para identificar o usuário e controlar o acesso (nome, usuário,
  matrícula, setor, cargo, e-mail institucional e motivo do acesso).
- **Auditoria:** acessos e alterações ficam registrados, com o IP, e podem ser consultados pelo administrador. O
  sistema não apaga esses registros sozinho; o prazo de guarda deve ser definido pela Secretaria.

## 12. Organização do código

| Pasta | Conteúdo |
|---|---|
| `config/` | Configurações do Django e endereços principais |
| `contas/` | Usuários, login, sessão, limite de tentativas, autorização de cadastro |
| `contratos/regras.py` | Regras de negócio: situação, valores, parcelas, extrato, projeção, recomendações |
| `contratos/servicos.py` | Alterações nos dados, sempre com responsável e auditoria |
| `contratos/` (demais) | Modelos, telas, importação, exportação e resumo diário |
| `auditoria/` | Log de auditoria e sua tela de consulta |
| `templates/`, `static/` | Telas e arquivos estáticos. Tudo é servido localmente, sem CDN |
| `static/css/prototipo.css` | CSS do protótipo aprovado, sem alterações. Complementos ficam em `app.css` |
| `deploy/`, `scripts/` | Implantação, certificado, backup e restauração |
