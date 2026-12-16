-- MySQL schema (optional). By default the app auto-creates a SQLite DB.
CREATE DATABASE IF NOT EXISTS careercompass;
USE careercompass;
CREATE TABLE IF NOT EXISTS users(id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100), email VARCHAR(120) UNIQUE, pw VARCHAR(255));
CREATE TABLE IF NOT EXISTS profile(user_id INT PRIMARY KEY, data LONGTEXT);
