DROP DATABASE IF EXISTS precision_payroll;
CREATE DATABASE precision_payroll
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE precision_payroll;

CREATE TABLE users (
    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    staff_no VARCHAR(30) NOT NULL UNIQUE,
    full_name VARCHAR(150) NOT NULL,
    department VARCHAR(100) NOT NULL DEFAULT 'Operations',
    job_title VARCHAR(100) NOT NULL DEFAULT 'Staff',
    role ENUM('employee', 'hr', 'admin') NOT NULL DEFAULT 'employee',
    password_hash VARCHAR(255) NOT NULL,
    must_change_password TINYINT(1) NOT NULL DEFAULT 1,
    basic_salary DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    allowances DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    leave_balance INT NOT NULL DEFAULT 21,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE payslips (
    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    employee_id INT UNSIGNED NOT NULL,
    pay_month TINYINT UNSIGNED NOT NULL,
    pay_year SMALLINT UNSIGNED NOT NULL,
    basic_salary DECIMAL(12, 2) NOT NULL,
    allowances DECIMAL(12, 2) NOT NULL,
    gross_pay DECIMAL(12, 2) NOT NULL,
    sha DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    nssf DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    paye DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    deductions DECIMAL(12, 2) NOT NULL,
    taxable_pay DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    net_pay DECIMAL(12, 2) NOT NULL,
    file_path VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_emp_period (employee_id, pay_year, pay_month),
    CONSTRAINT fk_payslip_user FOREIGN KEY (employee_id) REFERENCES users(id) ON DELETE RESTRICT
);

CREATE TABLE work_sites (
    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    latitude DECIMAL(10, 7) NOT NULL,
    longitude DECIMAL(10, 7) NOT NULL,
    radius_meters INT UNSIGNED NOT NULL DEFAULT 200,
    is_active TINYINT(1) NOT NULL DEFAULT 1
);

CREATE TABLE attendance (
    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    employee_id INT UNSIGNED NOT NULL,
    site_id INT UNSIGNED NULL,
    clock_in_at DATETIME NOT NULL,
    clock_out_at DATETIME NULL,
    in_lat DECIMAL(10, 7) NOT NULL,
    in_lng DECIMAL(10, 7) NOT NULL,
    status ENUM('on_site', 'outside_location') NOT NULL,
    CONSTRAINT fk_att_user FOREIGN KEY (employee_id) REFERENCES users(id) ON DELETE RESTRICT
);

-- Seed the three geofenced hubs (update exact gate pins from Google Maps as needed)
INSERT INTO work_sites (name, latitude, longitude, radius_meters) VALUES
('EABL Ruaraka', -1.2361111, 36.8811111, 200),
('Trio Complex', -1.2325000, 36.8840000, 200),
('Cold Solutions Tatu City', -1.1400000, 36.8350000, 250);