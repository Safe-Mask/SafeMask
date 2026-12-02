# Plano A — demonstração local na rede (notebook como servidor)

> Objetivo: rodar o SafeMask inteiro no notebook e deixar a plateia entrar
> pelo navegador na mesma rede Wi-Fi, enviando PDFs de exemplo. Sem nuvem, sem
> Render, sem depender de internet.

## Como funciona

O próprio backend serve o client na **mesma origem**. Quem abre
`http://IP-do-notebook:8000` cai direto no login — não precisa configurar
endereço de servidor. O banco é SQLite local e os PDFs originais ficam
cifrados no disco do notebook.

```
Navegador (plateia)  ──HTTP──>  notebook:8000
                                 ├── FastAPI (API + scan)
                                 ├── client web (mesma origem)
                                 └── SQLite + uploads + .plan_a/
```

## Subir (um comando)

```bash
scripts/plan_a_local.sh
```

Na primeira vez ele:

1. gera os PDFs de exemplo em `backend/.plan_a/pasta/`;
2. cria o banco SQLite `backend/.plan_a/safemask.db`;
3. cria o admin e já troca a senha inicial (sem bloqueio de primeiro acesso);
4. sobe a API em `0.0.0.0:8000` e serve o client.

O terminal mostra a URL local e a URL da rede, por exemplo:

```
 Neste notebook : http://127.0.0.1:8000
 Na rede local  : http://192.168.0.29:8000
 Login          : admin@safemask.example.com
 Senha          : SafeMask123!
```

Para começar do zero (apaga banco, chave e PDFs):

```bash
scripts/plan_a_local.sh --reset
```

Para outra senha de admin:

```bash
PLAN_A_SENHA='MinhaSenhaForte!' scripts/plan_a_local.sh --reset
```

## Rede e hotspot

Formas de colocar a plateia na mesma rede:

1. **Hotspot do celular (mais simples e confiável):** conecte o notebook no
   hotspot do celular e peça para a plateia conectar no mesmo hotspot.
2. **Hotspot do notebook (GNOME):** Configurações → Wi-Fi → menu de três
   pontos → *Ligar hotspot Wi-Fi*.
3. **Hotspot via terminal (Linux):**

   ```bash
   nmcli device wifi hotspot ifname wlan0 ssid SafeMask password 'safemask123'
   ```

   O nome da interface pode variar (`ip link`). Em alguns adaptadores o modo
   hotspot derruba a internet do notebook; por isso o hotspot do celular é o
   mais seguro para a apresentação.

A URL a divulgar é a que o script imprime em **Na rede local**. Ela muda se o
notebook trocar de rede — confira no terminal antes de apresentar.

## Firewall

Se o notebook usa `ufw` e ele estiver ativo, libere a porta:

```bash
sudo ufw allow 8000/tcp
```

O script avisa quando detecta `ufw` ativo. Em redes com isolamento de
clientes (Wi-Fi de visitantes), um aparelho pode não enxergar o outro; nesse
caso use o hotspot do celular.

## Roteiro da plateia

1. Abrir `http://IP-do-notebook:8000`.
2. Entrar com o admin (ou com a conta que o apresentador criar).
3. Ver o **Painel** com os PDFs de exemplo já processados.
4. Em **Documentos**, abrir um documento e baixar a versão tarjada.
5. Em **Novo upload**, enviar um PDF próprio (dados fictícios).
6. Esperar alguns segundos (scan) e abrir o documento na lista.
7. Se quiser, mostrar **Auditoria** com os acessos e uploads.

## O que fica no disco

| Caminho | Conteúdo |
| --- | --- |
| `backend/.plan_a/safemask.db` | banco SQLite |
| `backend/.plan_a/chave.key` | chave de cifra dos originais |
| `backend/.plan_a/secret.key` | segredo dos tokens JWT |
| `backend/.plan_a/pasta/` | pasta monitorada (PDFs de exemplo) |
| `backend/uploads/` | originais cifrados e tarjados |

Esses caminhos são locais e estão no `.gitignore`. **Não** apague
`chave.key` com o banco em uso: sem ela os originais ficam ilegíveis. Se for
reutilizar o banco, faça backup de `.plan_a/`.

## Registro — acesso pelo celular (validado)

O acesso pelo celular funciona quando:

1. O celular está no **mesmo SSID** do notebook e com IP na mesma faixa
   (ex.: notebook `192.168.0.29`, celular `192.168.0.x`). Abrir
   `http://<gateway>` no celular confirma que ele está na rede local.
2. **Dados móveis e VPN estão desligados**. Com "Wi-Fi assist" ou VPN, o
   celular pode mandar o tráfego para a operadora e nunca chegar ao notebook.
3. A URL é digitada completa, com `http://` e a porta:
   `http://192.168.0.29:8000`.

Diagnóstico rápido quando não abre:

- No notebook, `curl http://<IP-do-notebook>:8000/` deve responder `200`.
- No terminal do servidor, cada acesso do celular aparece como
  `INFO: <IP-do-celular> - "GET / HTTP/1.1" 200 OK`. Se não aparece nada vindo
  do celular, o problema é rede/VPN, não o SafeMask.
- `ip neigh` no notebook lista os dispositivos que responderam na mesma rede;
  ajuda a confirmar que o celular está na mesma faixa.
- Se o `ufw` estiver ativo, libere a porta: `sudo ufw allow 8000/tcp`.

## Cuidados na apresentação

- Deixe o notebook na tomada e desative a suspensão automática.
- Teste a URL da rede em **outro** aparelho antes de começar.
- Não exponha a porta 8000 para a internet; é uma demo de rede local.
- O scan roda no notebook: muitos uploads simultâneos podem deixar a fila
  lenta; para a demo, envie um ou dois PDFs por vez.
- Se o navegador mostrar versão antiga, faça recarregamento forçado
  (`Ctrl+Shift+R`).

## Problemas comuns

| Sintoma | Causa provável | Ação |
| --- | --- | --- |
| "Site não encontrado" em outro aparelho | IP mudou / redes diferentes | confirmar IP no terminal e mesma rede |
| Celular não abre a URL | outra rede, dados móveis ou VPN | usar o mesmo Wi-Fi, desligar dados/VPN e testar `http://<gateway>` |
| Celular abre busca do Google | URL digitada sem `http://` | digitar `http://<IP>:8000` completo |
| Log não mostra o celular | tráfego não chegou ao notebook | revisar rede/VPN e firewall |
| Página não carrega, terminal ok | firewall | `sudo ufw allow 8000/tcp` |
| Login recusado | senha alterada em execução anterior | `scripts/plan_a_local.sh --reset` |
| Porta 8000 ocupada | outro processo | `SERVICE_PORTA=8010 scripts/plan_a_local.sh` |
| Documento não aparece | scan ainda na fila | aguardar alguns segundos e recarregar |
| Documento "não abre" após reiniciar | banco e chave de execuções diferentes | usar sempre o mesmo `backend/.plan_a/` |

## Parar

`Ctrl-C` no terminal onde o script está rodando. Ele encerra a API e a fila
de scan.
