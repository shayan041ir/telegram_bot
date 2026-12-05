CREATE TABLE admin_logs (
	id INTEGER NOT NULL, 
	actor VARCHAR(64) NOT NULL, 
	action VARCHAR(400) NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE archived_items (
	kind VARCHAR(12) NOT NULL, 
	item_id INTEGER NOT NULL, 
	PRIMARY KEY (kind, item_id)
);
CREATE TABLE blocked_users (
	user_id INTEGER NOT NULL, 
	PRIMARY KEY (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE TABLE categories (
	id INTEGER NOT NULL, 
	title VARCHAR(120) NOT NULL, 
	description TEXT, 
	is_active BOOLEAN NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (title)
);
CREATE TABLE channel_invites (
	id INTEGER NOT NULL, 
	order_id INTEGER NOT NULL, 
	channel_id INTEGER NOT NULL, 
	url VARCHAR(200) NOT NULL, 
	expires DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(order_id) REFERENCES orders (id), 
	FOREIGN KEY(channel_id) REFERENCES product_channels (id), 
	UNIQUE (url)
);
CREATE TABLE coin_packages (
	id INTEGER NOT NULL, 
	title VARCHAR(120) NOT NULL, 
	coins INTEGER NOT NULL, 
	toman INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE orders (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	title VARCHAR(180) NOT NULL, 
	price INTEGER NOT NULL, 
	delivered BOOLEAN NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (user_id, product_id), 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);
CREATE TABLE payment_requests (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	package_id INTEGER NOT NULL, 
	coins INTEGER NOT NULL, 
	toman INTEGER NOT NULL, 
	bank VARCHAR(700) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	receipt VARCHAR(512), 
	unique_photo VARCHAR(255), 
	reason VARCHAR(300) NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(package_id) REFERENCES coin_packages (id), 
	UNIQUE (unique_photo)
);
CREATE TABLE product_channels (
	id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	title VARCHAR(120) NOT NULL, 
	chat_id BIGINT NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);
CREATE TABLE products (
	id INTEGER NOT NULL, 
	category_id INTEGER NOT NULL, 
	title VARCHAR(180) NOT NULL, 
	description TEXT NOT NULL, 
	price_coins INTEGER NOT NULL, 
	photo_file_id VARCHAR(255), 
	is_active BOOLEAN NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(category_id) REFERENCES categories (id)
);
CREATE TABLE shop_settings (
	id INTEGER NOT NULL, 
	card VARCHAR(16) NOT NULL, 
	owner VARCHAR(120) NOT NULL, 
	guide VARCHAR(500) NOT NULL, 
	support VARCHAR(32) NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE users (
	id INTEGER NOT NULL, 
	telegram_id BIGINT NOT NULL, 
	username VARCHAR(64), 
	first_name VARCHAR(128) NOT NULL, 
	last_name VARCHAR(128), 
	coin_balance INTEGER NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE wallet_transactions (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	delta INTEGER NOT NULL, 
	note VARCHAR(300) NOT NULL, 
	reference VARCHAR(120) NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	UNIQUE (reference)
);
CREATE UNIQUE INDEX ix_users_telegram_id ON users (telegram_id);
CREATE INDEX ix_products_category_id ON products (category_id);
CREATE INDEX ix_products_title ON products (title);
CREATE INDEX ix_payment_requests_user_id ON payment_requests (user_id);
CREATE INDEX ix_payment_requests_status ON payment_requests (status);
CREATE INDEX ix_wallet_transactions_user_id ON wallet_transactions (user_id);
CREATE INDEX ix_product_channels_product_id ON product_channels (product_id);
CREATE INDEX ix_orders_user_id ON orders (user_id);
CREATE INDEX ix_channel_invites_order_id ON channel_invites (order_id);
INSERT INTO users (id,telegram_id,first_name,coin_balance) VALUES (1,111,'test',50);
INSERT INTO categories (id,title,is_active) VALUES (1,'old category',1);
INSERT INTO products (id,category_id,title,description,price_coins,is_active) VALUES (1,1,'original','',30,1);
INSERT INTO orders (id,user_id,product_id,title,price,delivered) VALUES (1,1,1,'purchased title',30,1);
INSERT INTO product_channels (id,product_id,title,chat_id,is_active) VALUES (1,1,'test',-1001111111,1);
INSERT INTO channel_invites (order_id,channel_id,url,expires) VALUES (1,1,'https://t.me/+first','2025-01-01'),(1,1,'https://t.me/+later','2025-02-01');
INSERT INTO coin_packages (id,title,coins,toman,is_active) VALUES (1,'legacy',80,100000,1);
INSERT INTO payment_requests (id,user_id,package_id,coins,toman,bank,status,reason,receipt,unique_photo)
VALUES (1,1,1,80,100000,'old instructions','review','','fixture-photo','fixture-unique');
