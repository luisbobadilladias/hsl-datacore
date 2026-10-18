-- A small ERP database for the CI end-to-end job: Spanish names, an accented column,
-- a header table and a line table, and a cancelled invoice.
create table "Ventas" ("IdVenta" int primary key, "Código Cliente" text not null,
    "FechaVenta" timestamp, "Monto" numeric(14, 2), updated_at timestamp);
insert into "Ventas" values (1, 'C1', '2026-09-15', 150000, now()), (2, 'C2', '2026-10-02', 99000.5, now());

create table clientes (codigo text primary key, razon_social text, ruc text, ciudad text);
insert into clientes values ('C1', 'Comercial Uno S.A.', '80012345-6', 'Asunción'), ('C2', 'Juan Pérez', '1234567', 'Luque');

create table articulos (cod_articulo text primary key, descripcion text, rubro text);
insert into articulos values ('A1', 'Yerba 500g', 'Almacén'), ('A2', 'Azúcar 1kg', 'Almacén');

create table ventas_detalle (nro_factura text, nro_linea int, fecha date, cod_cliente text,
    cod_articulo text, cantidad numeric(12, 2), precio numeric(14, 2), anulado char(1),
    primary key (nro_factura, nro_linea));
insert into ventas_detalle values
    ('001-001-0000001', 1, '2026-09-15', 'C1', 'A1', 10, 15000, 'N'),
    ('001-001-0000001', 2, '2026-09-15', 'C1', 'A2', 5, 8000, 'N'),
    ('001-001-0000002', 1, '2026-10-02', 'C2', 'A1', 2, 15500, 'N'),
    ('001-001-0000003', 1, '2026-10-03', 'C1', 'A2', 100, 8000, 'S'),
    ('001-001-0000004', 1, '2026-10-05', 'C1', 'A2', 20, 8200, 'N');
