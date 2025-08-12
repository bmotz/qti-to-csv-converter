#!/usr/bin/env python3
"""
QTI to CSV Converter for Canvas LMS (Long Format)
Converts QTI quiz export files from Canvas to long-format CSV
"""

import zipfile
import xml.etree.ElementTree as ET
import csv
import os
import sys
import argparse
import html
import re
from pathlib import Path


class QTIConverter:
    def __init__(self, zip_path, output_path=None):
        self.zip_path = zip_path
        self.output_path = output_path or zip_path.replace('.zip', '_converted.csv')
        self.questions = []
        
        # QTI namespaces - updated to handle Canvas Common Cartridge format
        self.namespaces = {
            'imscp': 'http://www.imsglobal.org/xsd/imsccv1p1/imscp_v1p1',
            'imsmd': 'http://www.imsglobal.org/xsd/imsmd_v1p2',
            'qti': 'http://www.imsglobal.org/xsd/ims_qtiasiv1p2',
            'imsqti': 'http://www.imsglobal.org/xsd/ims_qtiasiv1p2'
        }
    
    def clean_html(self, text):
        """Remove HTML tags and decode HTML entities with better handling"""
        if text is None:
            return ""
        
        # First decode HTML entities
        text = html.unescape(text)
        
        # Replace common HTML elements with appropriate text
        text = re.sub(r'<br\s*/?>', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'<p\s*/?>', ' ', text, flags=re.IGNORECASE)
        text = re.sub(r'</p>', ' ', text, flags=re.IGNORECASE)
        
        # Remove HTML tags
        text = re.sub('<.*?>', '', text)
        
        # Replace multiple spaces with single space
        text = re.sub(r'\s+', ' ', text)
        
        # Replace special spaces and characters
        text = text.replace('\xa0', ' ')  # non-breaking space
        text = text.replace('\u200b', '')  # zero-width space
        
        # Clean up quotes
        text = text.replace('"', '"').replace('"', '"')
        text = text.replace(''', "'").replace(''', "'")
        
        return text.strip()
    
    def extract_zip(self):
        """Extract the QTI zip file to a temporary directory"""
        extract_dir = self.zip_path.replace('.zip', '_extracted')
        with zipfile.ZipFile(self.zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_dir)
        return extract_dir
    
    def parse_manifest(self, extract_dir):
        """Parse the imsmanifest.xml file to find assessment items"""
        manifest_path = os.path.join(extract_dir, 'imsmanifest.xml')
        if not os.path.exists(manifest_path):
            raise FileNotFoundError(f"imsmanifest.xml not found in {extract_dir}")
        
        tree = ET.parse(manifest_path)
        root = tree.getroot()
        
        # Find all resource elements that contain assessment items
        resources = []
        
        # Try with the Canvas Common Cartridge namespace first
        for resource in root.findall('.//{http://www.imsglobal.org/xsd/imsccv1p1/imscp_v1p1}resource'):
            resource_type = resource.get('type')
            if resource_type and ('qti' in resource_type.lower() or 'assessment' in resource_type.lower()):
                # Look for file elements within the resource
                file_elem = resource.find('.//{http://www.imsglobal.org/xsd/imsccv1p1/imscp_v1p1}file')
                if file_elem is not None:
                    href = file_elem.get('href')
                    if href:
                        resources.append(os.path.join(extract_dir, href))
                # Also check for href directly on resource
                href = resource.get('href')
                if href:
                    resources.append(os.path.join(extract_dir, href))
        
        # If no resources found, try other namespace variations
        if not resources:
            # Try without namespace
            for resource in root.findall('.//resource'):
                resource_type = resource.get('type')
                if resource_type and ('qti' in resource_type.lower() or 'assessment' in resource_type.lower()):
                    # Look for file elements
                    file_elem = resource.find('.//file')
                    if file_elem is not None:
                        href = file_elem.get('href')
                        if href:
                            resources.append(os.path.join(extract_dir, href))
                    # Also check for href directly on resource
                    href = resource.get('href')
                    if href:
                        resources.append(os.path.join(extract_dir, href))
        
        # Remove duplicates while preserving order
        seen = set()
        unique_resources = []
        for r in resources:
            if r not in seen:
                seen.add(r)
                unique_resources.append(r)
        
        return unique_resources
    
    def parse_assessment(self, xml_path):
        """Parse an assessment XML file and extract questions in detail"""
        tree = ET.parse(xml_path)
        root = tree.getroot()
        
        questions = []
        
        # Define the QTI namespace
        ns = {'qti': 'http://www.imsglobal.org/xsd/ims_qtiasiv1p2'}
        
        # Get assessment title
        assessment_title = root.get('title', 'Unknown Assessment')
        
        # Try with namespace first
        items = root.findall('.//qti:item', ns)
        
        # If no items found with namespace, try without
        if not items:
            items = root.findall('.//item')
        
        print(f"    Found {len(items)} items in the assessment")
        
        question_number = 0
        for item in items:
            question_number += 1
            
            # Get question metadata
            question_id = item.get('ident', f'q_{question_number}')
            question_title = item.get('title', f'Question {question_number}')
            
            # Initialize question data
            question_stem = ''
            response_options = []
            correct_answer_id = ''
            question_type = ''
            points_possible = 1.0  # default
            
            # Try to get points from metadata
            metadata = item.find('.//qti:qtimetadata', ns)
            if metadata is None:
                metadata = item.find('.//qtimetadata')
            
            if metadata is not None:
                metadata_fields = metadata.findall('.//qti:qtimetadatafield', ns)
                if not metadata_fields:
                    metadata_fields = metadata.findall('.//qtimetadatafield')
                
                for field in metadata_fields:
                    label_elem = field.find('.//qti:fieldlabel', ns)
                    if label_elem is None:
                        label_elem = field.find('.//fieldlabel')
                    
                    entry_elem = field.find('.//qti:fieldentry', ns)
                    if entry_elem is None:
                        entry_elem = field.find('.//fieldentry')
                    
                    if label_elem is not None and entry_elem is not None:
                        if label_elem.text == 'points_possible':
                            try:
                                points_possible = float(entry_elem.text)
                            except (ValueError, TypeError):
                                points_possible = 1.0
                        elif label_elem.text == 'question_type':
                            question_type = entry_elem.text
            
            # Find question text
            presentation = item.find('.//qti:presentation', ns)
            if presentation is None:
                presentation = item.find('.//presentation')
            
            if presentation is not None:
                # Get the main question text
                material = presentation.find('.//qti:material', ns)
                if material is None:
                    material = presentation.find('.//material')
                    
                if material is not None:
                    mattext = material.find('.//qti:mattext', ns)
                    if mattext is None:
                        mattext = material.find('.//mattext')
                    
                    if mattext is not None and mattext.text:
                        question_stem = self.clean_html(mattext.text)
                
                # Multiple choice questions
                response_lid = presentation.find('.//qti:response_lid', ns)
                if response_lid is None:
                    response_lid = presentation.find('.//response_lid')
                    
                if response_lid is not None:
                    if not question_type:
                        question_type = 'multiple_choice_question'
                    
                    render_choice = response_lid.find('.//qti:render_choice', ns)
                    if render_choice is None:
                        render_choice = response_lid.find('.//render_choice')
                        
                    if render_choice is not None:
                        response_labels = render_choice.findall('.//qti:response_label', ns)
                        if not response_labels:
                            response_labels = render_choice.findall('.//response_label')
                            
                        for idx, response_label in enumerate(response_labels, 1):
                            option_id = response_label.get('ident', f'opt_{idx}')
                            material = response_label.find('.//qti:material', ns)
                            if material is None:
                                material = response_label.find('.//material')
                                
                            option_text = ''
                            if material is not None:
                                mattext = material.find('.//qti:mattext', ns)
                                if mattext is None:
                                    mattext = material.find('.//mattext')
                                    
                                if mattext is not None and mattext.text:
                                    option_text = self.clean_html(mattext.text)
                            
                            response_options.append({
                                'id': option_id,
                                'text': option_text,
                                'position': idx
                            })
            
            # Find correct answer
            resprocessing = item.find('.//qti:resprocessing', ns)
            if resprocessing is None:
                resprocessing = item.find('.//resprocessing')
                
            if resprocessing is not None:
                respconditions = resprocessing.findall('.//qti:respcondition', ns)
                if not respconditions:
                    respconditions = resprocessing.findall('.//respcondition')
                    
                for respcondition in respconditions:
                    setvar = respcondition.find('.//qti:setvar', ns)
                    if setvar is None:
                        setvar = respcondition.find('.//setvar')
                        
                    if setvar is not None and setvar.text:
                        try:
                            score = float(setvar.text)
                            if score > 0:
                                conditionvar = respcondition.find('.//qti:conditionvar', ns)
                                if conditionvar is None:
                                    conditionvar = respcondition.find('.//conditionvar')
                                    
                                if conditionvar is not None:
                                    varequal = conditionvar.find('.//qti:varequal', ns)
                                    if varequal is None:
                                        varequal = conditionvar.find('.//varequal')
                                        
                                    if varequal is not None and varequal.text:
                                        correct_answer_id = varequal.text.strip()
                        except (ValueError, TypeError):
                            pass
            
            # Store question data
            if question_stem:  # Only add if we found a question
                questions.append({
                    'assessment_title': assessment_title,
                    'question_number': question_number,
                    'question_id': question_id,
                    'question_title': question_title,
                    'question_stem': question_stem,
                    'question_type': question_type,
                    'points_possible': points_possible,
                    'response_options': response_options,
                    'correct_answer_id': correct_answer_id
                })
        
        return questions
    
    def convert(self):
        """Main conversion process"""
        print(f"Processing: {self.zip_path}")
        
        # Extract zip file
        extract_dir = self.extract_zip()
        print(f"Extracted to: {extract_dir}")
        
        try:
            # Parse manifest
            resource_files = self.parse_manifest(extract_dir)
            print(f"Found {len(resource_files)} assessment resource(s)")
            
            # Parse each resource file
            for resource_file in resource_files:
                if os.path.exists(resource_file):
                    print(f"Processing: {os.path.basename(resource_file)}")
                    questions = self.parse_assessment(resource_file)
                    if questions:
                        print(f"  - Found {len(questions)} questions")
                        self.questions.extend(questions)
                    else:
                        print(f"  - No questions found in this file")
                else:
                    print(f"Warning: File not found: {resource_file}")
            
            # Write to CSV in long format
            if self.questions:
                self.write_long_format_csv()
                total_questions = len(self.questions)
                total_options = sum(len(q['response_options']) for q in self.questions)
                print(f"\nSuccessfully converted {total_questions} questions")
                print(f"Total rows in CSV: {total_options} (one per response option)")
                print(f"Output file: {self.output_path}")
            else:
                print("\nNo questions were found in the QTI files.")
                print("This might indicate a different QTI format that needs additional parsing logic.")
            
        finally:
            # Clean up extracted files
            import shutil
            if os.path.exists(extract_dir):
                shutil.rmtree(extract_dir)
                print(f"Cleaned up temporary files")
    
    def write_long_format_csv(self):
        """Write the parsed questions to a CSV file in long format"""
        with open(self.output_path, 'w', newline='', encoding='utf-8-sig') as csvfile:
            fieldnames = [
                'assessment_title',
                'question_number',
                'question_id',
                'question_title',
                'question_stem',
                'question_type',
                'points_possible',
                'option_position',
                'option_id', 
                'option_text',
                'is_correct'
            ]
            
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            writer.writeheader()
            
            for question in self.questions:
                # Write one row per response option
                for option in question['response_options']:
                    is_correct = 1 if option['id'] == question['correct_answer_id'] else 0
                    
                    writer.writerow({
                        'assessment_title': question['assessment_title'],
                        'question_number': question['question_number'],
                        'question_id': question['question_id'],
                        'question_title': question['question_title'],
                        'question_stem': question['question_stem'],
                        'question_type': question['question_type'],
                        'points_possible': question['points_possible'],
                        'option_position': option['position'],
                        'option_id': option['id'],
                        'option_text': option['text'],
                        'is_correct': is_correct
                    })


def main():
    parser = argparse.ArgumentParser(description='Convert QTI quiz files from Canvas to long-format CSV')
    parser.add_argument('input_file', help='Path to the QTI .zip file')
    parser.add_argument('-o', '--output', help='Output CSV file path (default: input_file_converted.csv)')
    
    args = parser.parse_args()
    
    if not os.path.exists(args.input_file):
        print(f"Error: Input file '{args.input_file}' not found")
        sys.exit(1)
    
    if not args.input_file.endswith('.zip'):
        print("Warning: Input file doesn't have .zip extension")
    
    converter = QTIConverter(args.input_file, args.output)
    
    try:
        converter.convert()
    except Exception as e:
        print(f"Error during conversion: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
