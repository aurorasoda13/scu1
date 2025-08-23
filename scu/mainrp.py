#!/usr/bin/env python
# -*- coding: utf-8 -*-

import RPi.GPIO as GPIO
from mfrc522 import SimpleMFRC522
import spidev
import time
from RPLCD.i2c import CharLCD
import psycopg2
import datetime # Importa il modulo datetime

# --- Inizializzazione del lettore RFID ---
# Assicurati che SimpleMFRC522() sia inizializzato correttamente con il pin RST
# reader = SimpleMFRC522(RST=25) # Se la tua versione della libreria richiede il pin RST
reader = SimpleMFRC522() # Se non richiede RST o usa un default

print("Avvicina la tua carta RFID al lettore...")
# La visualizzazione del messaggio sull'LCD viene spostata dopo la sua inizializzazione
# per evitare l'errore "lcd not defined".

print()

# --- Connessione al database (Spostata fuori dal ciclo while) ---
connection = None
try:
    connection = psycopg2.connect(
        user="postgres.eyhuidxkqwegdjqfubfp",
        password="ks4grAGXzGAQm5w1",
        host="aws-0-eu-north-1.pooler.supabase.com",
        port=5432,
        dbname="postgres"
    )
    connection.autocommit = False # Disabilita l'autocommit per usare `connection.commit()` in modo esplicito
    print("Connessione al database stabilita.")
except psycopg2.Error as e:
    print(f"Errore durante la connessione al database: {e}")
    print("Verifica le credenziali, l'indirizzo host e la connettività di rete.")
    # Se la connessione al DB fallisce, è inutile continuare
    exit()
except Exception as e:
    print(f"Errore generico di connessione: {e}")
    exit()

# --- Inizializzazione dell'LCD (Spostata fuori dal ciclo while) ---
lcd = None
try:
    lcd = CharLCD(i2c_expander='PCF8574', address=0x27, port=1, cols=16, rows=2, dotsize=8)
    lcd.clear()
    print("LCD inizializzato.")
    # Il messaggio iniziale viene visualizzato qui, solo dopo che l'LCD è pronto.
    lcd.cursor_pos = (0, 0)
    lcd.write_string("Avvicina la tua")
    lcd.cursor_pos = (1, 0)
    lcd.write_string("carta RFID...")
except Exception as e:
    print(f"Errore durante l'inizializzazione dell'LCD: {e}")
    print("Controlla il cablaggio e l'indirizzo I2C (usa 'sudo i2cdetect -y 1').")


try:
    while True:
        id, text = reader.read()
        
        # Converte l'ID in formato esadecimale con spazi tra i byte
        if isinstance(id, int):
            id_hex_raw = f"{id:08X}"
            id_formatted = " ".join([id_hex_raw[i:i+2] for i in range(0, len(id_hex_raw), 2)])
        else:
            id_formatted = "ID non valido"
            print("Errore: ID letto non è un numero intero.")
            time.sleep(2)
            # Ripristina il messaggio di "avvicina la carta" se l'ID non è valido
            if lcd:
                lcd.clear()
                lcd.cursor_pos = (0, 0)
                lcd.write_string("Avvicina la tua")
                lcd.cursor_pos = (1, 0)
                lcd.write_string("carta RFID...")
            continue

        print("UID della carta:", id_formatted)
        
        user_name_to_display = "Sconosciuto" # Valore di default
        action_message = "Errore"

        # Ottiene l'ora e la data locali del Raspberry Pi
        current_timestamp = datetime.datetime.now()
        current_date_str = current_timestamp.strftime('%Y-%m-%d')
        current_time_str = current_timestamp.strftime('%H:%M:%S')

        # Calcola l'ora di uscita prevista 5 ore dopo, indipendentemente dall'azione
        predicted_exit_time = current_timestamp + datetime.timedelta(hours=5)
        predicted_exit_time_str = predicted_exit_time.strftime('%H:%M:%S')
        print(f"Ora di uscita prevista: {predicted_exit_time_str}")

        try:
            # Apriamo un nuovo cursore per ogni blocco di query
            with connection.cursor() as cursor:
                # 1. Cerca l'utente per nome
                sql_get_user = "SELECT nome FROM utente WHERE id = %s"
                cursor.execute(sql_get_user, (id_formatted,))
                nome_tupla = cursor.fetchone()

                if nome_tupla:
                    user_name_to_display = nome_tupla[0]
                    print("Nome utente trovato:", user_name_to_display)
                else:
                    # Utente non trovato, inseriscilo e usa un nome temporaneo
                    user_name_to_display = "Nuovo Utente"
                    print("Nessun utente trovato con questo ID. Inserimento in corso...")
                    sql_insert_user = "INSERT INTO utente (id, nome) VALUES (%s, %s)"
                    cursor.execute(sql_insert_user, (id_formatted, user_name_to_display))
                    print("Nuovo utente inserito con ID:", id_formatted)
                
            # 2. Gestisci il registro (entrata/uscita)
            with connection.cursor() as cursor:
                # Cerca l'ultimo record di entrata per questo utente
                sql_last_entry = "SELECT id, oraentrata, orauscita FROM registro WHERE idutente = %s ORDER BY dataentrata DESC, oraentrata DESC LIMIT 1"
                cursor.execute(sql_last_entry, (id_formatted,))
                last_record = cursor.fetchone()

                if last_record and last_record[2] is None: # Se esiste un record e orauscita è NULL
                    # L'utente sta uscendo
                    print("Registrazione uscita...")
                    action_message = "Arrivederci"
                    # Modifica la query per usare le variabili di data e ora locali
                    sql_update_exit = "UPDATE registro SET orauscita=%s, datauscita=%s WHERE id=%s"
                    cursor.execute(sql_update_exit, (current_time_str, current_date_str, last_record[0]))
                    flag = 0
                    if current_date_str != last_record[1].strftime('%Y-%m-%d'):
                        sql_update_exit = "UPDATE registro SET datauscita='NULL', orauscita= 'NULL' WHERE id=%s"
                        cursor.execute(sql_update_exit, (last_record[0]))
                        flag=1
                elif flag == 1:
                    # L'utente sta entrando (non c'è un record o l'ultimo ha già un'uscita)
                    print("Registrazione entrata...")
                    action_message = "Benvenut*"
                    # Modifica la query per usare le variabili di data e ora locali
                    sql_insert_entry = "INSERT INTO registro (oraentrata, dataentrata, idutente) VALUES (%s, %s, %s)"
                    cursor.execute(sql_insert_entry, (current_time_str, current_date_str, id_formatted))

            # Esegui il commit delle transazioni
            connection.commit()
            print("Transazione completata con successo.")
        
        except psycopg2.Error as db_err:
            connection.rollback() # Annulla tutte le modifiche in caso di errore
            print(f"Errore del database: {db_err}. Transazione annullata.")
            user_name_to_display = "Errore DB"
            action_message = "Errore"
        except Exception as e:
            connection.rollback()
            print(f"Errore generico durante l'interazione con il database: {e}. Transazione annullata.")
            user_name_to_display = "Errore"
            action_message = "Errore"

        # --- Visualizzazione su LCD ---
        if lcd:
            try:
                lcd.clear()
                lcd.cursor_pos = (0, 0)
                
                # Visualizza i messaggi in modo condizionale e corretto
                if action_message == "Benvenut*":
                    lcd.write_string(f"{action_message} {user_name_to_display[:16].ljust(16)}")
                    time.sleep(1)  # Attendi un attimo prima di mostrare l'uscita prevista
                    lcd.cursor_pos = (0, 0)
                    lcd.write_string(f"Uscita prevista:")
                    lcd.cursor_pos = (1, 0)
                    lcd.write_string(predicted_exit_time_str[:16].ljust(16))
                elif action_message == "Arrivederci":
                    lcd.write_string(f"{action_message} {user_name_to_display[:16].ljust(16)}")
                else: # Gestione degli errori
                    lcd.write_string(f"{action_message} {user_name_to_display[:16].ljust(16)}")

                time.sleep(3)
                lcd.clear()
                # Aggiunge il messaggio di ripristino per la lettura successiva
                lcd.cursor_pos = (0, 0)
                lcd.write_string("Avvicina la tua")
                lcd.cursor_pos = (1, 0)
                lcd.write_string("carta RFID...")
                print("Messaggio visualizzato su LCD.")
            except Exception as e:
                print(f"Errore durante la scrittura sull'LCD: {e}")
                print("Potrebbe esserci un problema con l'LCD.")
        else:
            print(f"LCD non disponibile. Visualizzazione su console: {action_message} {user_name_to_display}")

        time.sleep(2)
        print("Avvicina la tua carta RFID al lettore...")
        print()

except KeyboardInterrupt:
    print("\nProgramma terminato dall'utente.")
except Exception as e:
    print(f"Si è verificato un errore critico: {e}")
finally:
    # --- Pulizia finale ---
    if connection:
        connection.close()
        print("Connessione al database chiusa.")
    if lcd:
        lcd.close()
        print("LCD spento e risorse rilasciate.")
    GPIO.cleanup()
    print("Pulizia GPIO completata.")
