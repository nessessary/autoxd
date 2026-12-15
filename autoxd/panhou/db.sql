########################
# 2012-6-11
# ������ʷ����


# ��¼��Ʊ��ʱ����
drop table if exists fenshi;
create table fenshi (
id bigint(20) unsigned not null auto_increment primary key,
stock_code varchar(7) not null index key,			#��Ʊ����, ��blob�ֶκ���������
fenshi_day date not null,							#��ʱ����
fenshi_data blob not null							#��ʱ����
);

#��Ʊ������Ϣ
drop table if exists gupiao;
create table gupiao (
id int(7) unsigned not null auto_increment primary key,
stock_code varchar(7) not null unique key,			#��Ʊ����
stock_name varchar(10) not null unique key,			#��Ʊ����
ActiveCapital float unsigned not null,					#��ͨ�ɱ�
J_hy varchar(10) not null,							#������ҵ
J_zgb float unsigned not null,							#�ܹɱ�
J_zzc float not null,							#���ʲ�
J_mgsy float(5,2) not null							#ÿ������
)charset=gb2312;

#�������
#[�������][14:5430] 600665/���Դ, �������/11, 6.233491/0.000000
drop table if exists zljk;
create table zljk (
id int(10) unsigned not null auto_increment primary key,
zljk_time datetime not null ,				#������ʱ��
stock_code varchar(7) not null ,			#��Ʊ����
stock_name varchar(10) not null,			#��Ʊ����
zljk_type varchar(12) not null,				#��������
val float not null,							#�ٷֱ�
volume float not null,						#����
UNIQUE KEY `unique_id` (zljk_time, stock_code, stock_name, zljk_type),
index `index1` (zljk_time),
index `index2` (stock_code)
)charset=gb2312;

#��k������
drop table if exists kline;
create table kline (
id bigint(20) unsigned not null auto_increment primary key,
stock_code varchar(7) not null,				#��Ʊ����
kline_time date not null,					#k������
kline_open float,							#���̼�
kline_high float,							#��߼�
kline_low float,							#��ͼ�
kline_close float,							#���̼�
kline_volume float,							#�ɽ���
kline_amount float,							#�ɽ����
unique key `unique_id` (stock_code, kline_time),
index `index1` (stock_code),
index `index2` (kline_time)
)charset=gb2312;


#��ʱ����Ľ����
#�Է�ʱ���ݽ������㣬 �ѽ���浽����
drop table if exists fenshi_yunshuan;
create table fenshi_yunshuan (
id bigint(20) unsigned not null auto_increment primary key,
fenshi_id bigint(20) not null unique key,	#��ʱ�����
f1 varchar(10) not null,					#������, �Ÿ����ߣ� ��ʱ����Ѹ������
f2 varchar(10) not null,					#���±���
f3 varchar(10) not null,	
f4 varchar(10) not null,	
f5 varchar(10) not null,	
f6 varchar(10) not null,	
f7 varchar(10) not null,
index `index1` (fenshi_id) 	
)charset=gb2312;

#����ͬ��˳����ָ��close����,������ ֱ�ӱ�����redis��
drop table if exists ths_bankuai;
create table ths_bankuai (
id bigint(20) unsigned not null auto_increment primary key,
name varchar(30) not null,				#��Ʊ����
t date not null,					#k������
c float,							#���̼�
v float,							#��߼�
unique key `unique_id` (name, t)
)charset=gb2312;
#python������ת��gbk, ��ȡֱ����utf8


###################################
#2016/6/28 ���ڶ�
#��¼ʵ�̽��ף�Ϊ���̺����
#�ʽ��, ÿ������̺��ʽ����
#���|����|�ο���ֵ|�ʲ�|ӯ��
drop table if exists tc_zhijin;
create table tc_zhijin (
id bigint(20) unsigned not null auto_increment primary key,
t datetime not null,			#����ʱ��
yu_e float,
ke_yong float,
shi_zhi float,
zhi_can float,
yin_kui float
)charset=utf8;

#�ɽ���¼
#ɾ�����õ��ֶΣ� ֻ��������Ҫ���ֶ�
drop table if exists tc_chenjiao;
create table tc_chenjiao (
id bigint(20) unsigned not null auto_increment primary key,
t datetime not null,			#�ɽ�ʱ��
stock_code varchar(7) not null, #��Ʊ����
is_sell int(1) not null,		#�����־(��0��1)
num int(7) not null,			#�ɽ�����
price float not null,			#�ɽ��۸�
money float not null,			#�ɽ����
trade_id int(10) not null,		#�ɽ����
unique key `unique_id` (trade_id)
)charset=utf8;

-- save cnn boll pattern recognition
drop table if exists boll_cnn_pattern_recognition;
create table boll_cnn_pattern_recognition (
id int(10) unsigned not null auto_increment primary key,
t varchar(20) not null,     -- five minute
stock_code varchar(7) not null,
label varchar(2) not null,
unique key unique_id (t, stock_code)
)charset=utf8;

-- save five_close boll tech
drop table if exists five_boll;
create table five_boll (
id bigint(10) unsigned not null auto_increment primary key,
stock_code varchar(7) not null,
index int(8) not null,
boll_h float not null,
boll_v float not null,
boll_zz_slope float not null,
boll_w float not null,
adx float not null,
pdi float not null,
mdi float not null,
rsi float not null,
close_clust1 float not null,
close_clust2 float not null
)charset=utf8;

-- save fund
drop table if exists fund;
create table fund (
id bigint(10) unsigned not null auto_increment primary key,
code varchar(20) not null,
code_name varchar(60) not null,
report_date date not null,
ranking int(2) not null,
stock_symbol varchar(30) not null,
stock_name varchar(80) not null,
ratio float not null,
stock_num float not null,
market_value float not null,
unique key `unique_id` (code, report_date, ranking)
)charset=utf8;

-- yc
drop table if exists yc;
create table yc (
id bigint(10) unsigned not null auto_increment primary key,
code varchar(10) not null,
corp varchar(20) not null,
name VARCHAR(20) NOT null,
adjust VARCHAR(6) NOT null,
jll  VARCHAR(20) NOT null,
yc_year int(6) NOT null,
report_date date not null,
unique key `unique_id` (code, corp, name, report_date,yc_year)
)charset=utf8;