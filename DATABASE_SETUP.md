# Configuração do PostgreSQL na Aiven

O bot usa PostgreSQL hospedado na Aiven. Configure a variável de ambiente
`DATABASE_URL` com a URI de conexão PostgreSQL fornecida pelo serviço Aiven.
Não coloque essa URI no código nem a envie para o repositório.

O bot exige TLS (`ssl=require`) e compartilha um único pool de conexões entre
os cogs. As tabelas são criadas automaticamente durante a inicialização.

Os registros do banco SQLite antigo não são importados. O arquivo local de
configuração do menu e o backup JSON do sistema de boost continuam sendo
sincronizados pelas rotinas existentes quando encontrados.